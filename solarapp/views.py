from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from django.http import JsonResponse
from django.contrib.auth import authenticate
from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework_simplejwt.tokens import RefreshToken
from .models import QuoteRequest, EnergyTransaction
from .models import Profile
from .serializers import QuoteRequestSerializer,EnergyOrderSerializer,EnergyTransactionSerializer
import requests
import random
from .weather_api import get_forecast
from .prediction import simple_predict
from .models import EnergyOrder, EnergyToken
import threading
import os,uuid
from .models import Device, ProductionData
from .production_alerts import evaluate_production_alert
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.core.mail import send_mail
from django.core.cache import cache
import hashlib
import logging
import math



TELEGRAM_BOT_TOKEN = "8084652463:AAGUVvnvNoNMQmEocqpROaFKqgHgP-C86ho"
TELEGRAM_CHAT_ID = "5698737028"


User = get_user_model()
logger = logging.getLogger(__name__)


def send_telegram_async(message: str):
    """Send telegram message in background thread"""
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        data = {"chat_id": TELEGRAM_CHAT_ID, "text": message}
        requests.post(url, data=data)
    except Exception as e:
        print("Telegram Error:", e)


def send_confirmation_email(to_email: str, name: str):
    """Send confirmation email to user"""
    subject = "MAC Solar - Consultation Request Received"
    message = f"""
    Hello {name},

    ✅ Thank you for submitting your solar consultation request.
    Our team will contact you within 24 hours.

    - MAC Solar Team
    """
    try:
        send_mail(
            subject,
            message,
            settings.DEFAULT_FROM_EMAIL,
            [to_email],
            fail_silently=False,
        )
    except Exception as e:
        print("Email Error:", e)

@api_view(['POST'])
def create_quote(request):
    serializer = QuoteRequestSerializer(data=request.data)

    if serializer.is_valid():
        quote = serializer.save()

        # Telegram message
        message = (
            f"📩 New Quote Request!\n\n"
            f"👤 Name: {quote.name}\n"
            f"📧 Email: {quote.email}\n"
            f"📞 Phone: {quote.phone}\n"
            f"🏙️ District: {quote.district}\n"
            f"💵 Monthly Bill: {quote.monthlyBill}\n"
            f"🏠 Rooftop Area: {quote.rooftopArea}\n"
            f"💬 Message: {quote.message or 'N/A'}\n"
            f"🕒 Submitted at: {quote.created_at.strftime('%Y-%m-%d %H:%M:%S')}"
        )

        # 🚀 Send Telegram in background
        threading.Thread(target=send_telegram_async, args=(message,)).start()

        # 📧 Send confirmation email to user
        threading.Thread(target=send_confirmation_email, args=(quote.email, quote.name)).start()

        # ⚡ Respond immediately
        return Response(
            {"message": "Quote request submitted successfully!"},
            status=status.HTTP_201_CREATED
        )

    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

def home(request):
    return JsonResponse({"message": "Solar Backend API is running ✅"})



@api_view(['POST'])
def calculate_emi(request):
    data = request.data

    cost = float(data.get('cost', 0))
    subsidy_percent = float(data.get('subsidy_percent', 0))
    down_payment = float(data.get('down_payment', 0))
    interest_rate = float(data.get('interest_rate', 0))
    tenure_years = int(data.get('tenure_years', 0))

    subsidy_amount = (subsidy_percent / 100) * cost
    net_cost = cost - subsidy_amount - down_payment

    R = (interest_rate / 12) / 100
    N = tenure_years * 12

    EMI = (net_cost * R * (1 + R) ** N) / ((1 + R) ** N - 1) if R > 0 else net_cost / N
    total_payment = EMI * N
    total_interest = total_payment - net_cost

    return Response({
        "original_cost": cost,
        "subsidy_amount": round(subsidy_amount, 2),
        "net_cost_after_subsidy": round(net_cost, 2),
        "emi_per_month": round(EMI, 2),
        "total_interest": round(total_interest, 2),
        "total_payment": round(total_payment, 2)
    })



@api_view(['POST'])
def register_user(request):
    name = request.data.get('name')
    email = request.data.get('email')
    phone = request.data.get('phone')
    password = request.data.get('password')
    address = request.data.get('address')
    accounttype = request.data.get('accounttype')

    if User.objects.filter(email=email).exists():
        return Response({'error': 'Email already exists'}, status=400)

    user = User.objects.create_user(
        username=email,  # still required by AbstractUser
        email=email,
        password=password,
        first_name=name
    )

    profile = user.profile
    profile.phone = phone
    profile.address = address
    profile.accounttype = accounttype
    profile.save()

    return Response({"message": "User registered successfully"}, status=201)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def user_profile(request):
    user = request.user
    profile = Profile.objects.get(user=user)
    devices = Device.objects.filter(user=user)

    data = {
        "name": user.first_name,
        "email": user.email,
        "phone": profile.phone,
        "address": profile.address,
        "accounttype": profile.accounttype,
        "devices": [
            {
                "id": d.id,
                "name": d.name,
                "status": d.status,
                "token": d.token,
                "serial_number": d.serial_number,
                "location": d.location,
                "capacity_kw": d.capacity_kw,
                "installation_date": d.installation_date,
                "manufacturer": d.manufacturer,
                "description": d.description,
            }
            for d in devices
        ]
    }
    return Response(data)



API_KEY = os.getenv("WEATHER_API_KEY")

def get_forecast(city="Dehradun"):
    url = (
        f"https://api.openweathermap.org/data/2.5/forecast?"
        f"q={city}&appid={API_KEY}&units=metric"
    )
    try:
        response = requests.get(url).json()

        # Defensive checks
        if "list" not in response or len(response["list"]) < 9:
            return {"temp": 25, "humidity": 50, "clouds": 20, "sunlight": 80}

        next_day = response["list"][8]  # ~24h later
        return {
            "temp": next_day["main"]["temp"],
            "humidity": next_day["main"]["humidity"],
            "clouds": next_day["clouds"]["all"],
            "sunlight": 100 - next_day["clouds"]["all"],
        }
    except Exception as e:
        print("Weather API error:", e)
        return {"temp": 25, "humidity": 50, "clouds": 20, "sunlight": 80}

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def register_device(request):
    """Generate random token for user’s device"""
    token = uuid.uuid4().hex
    device = Device.objects.create(
        user=request.user,
        name=request.data.get("name", "My Inverter"),
        token=token
    )
    return Response({"device_id": device.id, "token": device.token})

@api_view(["POST"])
def post_production(request):
    """ESP32 or simulator posts production data with token"""
    token = request.data.get("token")
    try:
        production = float(request.data.get("production"))
        if not math.isfinite(production) or production < 0:
            raise ValueError
    except (TypeError, ValueError):
        return Response({"error": "Production must be a finite non-negative number."}, status=400)
    try:
        device = Device.objects.get(token=token)
        reading = ProductionData.objects.create(device=device, production=production)
        evaluate_production_alert(device, reading)
        return Response({"status": "ok", "production": production})
    except Device.DoesNotExist:
        return Response({"error": "Invalid device token"}, status=400)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def mydata(request):
    """Return production history for logged-in user"""
    devices = Device.objects.filter(user=request.user)
    data = ProductionData.objects.filter(device__in=devices).order_by("-timestamp")[:20]
    return Response([{"production": d.production, "timestamp": d.timestamp} for d in data])






@api_view(["GET"])
def energypredict(request):
    # Simulate today’s production
    today_prod = round(random.uniform(40, 50), 1)
    consumption = round(today_prod * 0.7, 1)
    surplus = round(today_prod - consumption, 1)

    # Get tomorrow’s forecast
    weather = get_forecast("Dehradun")
    sunlight = weather.get("sunlight", 50)

    # Simple prediction formula
    predicted_next_day = round(today_prod * (0.7 + sunlight/100 * 0.3), 1)

    return Response({
        "today_production": today_prod,
        "consumption": consumption,
        "surplus": surplus,
        "credits": round(predicted_next_day * 10, 1),
        "weather": weather,
        "predicted_next_day": predicted_next_day
    })


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([AnonRateThrottle, UserRateThrottle])
def solar_roof_insights(request):
    """Return normalized rooftop insights without exposing the Google API key."""
    api_key = getattr(settings, "GOOGLE_MAPS_API_KEY", "")
    if not api_key:
        return Response({"available": False, "reason": "provider_not_configured"})

    address = str(request.data.get("address", "")).strip()[:300]
    latitude = request.data.get("latitude")
    longitude = request.data.get("longitude")
    try:
        if latitude is None or longitude is None:
            if not address:
                return Response({"error": "Enter an address or provide location coordinates."}, status=status.HTTP_400_BAD_REQUEST)
            geocode_response = requests.get(
                "https://maps.googleapis.com/maps/api/geocode/json",
                params={"address": address, "key": api_key}, timeout=12,
            )
            geocode_response.raise_for_status()
            geocode = geocode_response.json()
            if geocode.get("status") == "ZERO_RESULTS":
                return Response({"available": False, "reason": "address_not_found"})
            if geocode.get("status") != "OK" or not geocode.get("results"):
                return Response({"available": False, "reason": "provider_unavailable"})
            location = geocode["results"][0]["geometry"]["location"]
            latitude, longitude = location["lat"], location["lng"]
            address = geocode["results"][0].get("formatted_address", address)

        latitude, longitude = float(latitude), float(longitude)
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            return Response({"error": "Coordinates are outside the valid range."}, status=status.HTTP_400_BAD_REQUEST)
    except (TypeError, ValueError):
        return Response({"error": "Enter valid latitude and longitude coordinates."}, status=status.HTTP_400_BAD_REQUEST)
    except requests.RequestException:
        logger.warning("Solar planner geocoding request failed")
        return Response({"available": False, "reason": "provider_unavailable"})

    cache_digest = hashlib.sha256(f"{latitude:.5f},{longitude:.5f}".encode()).hexdigest()
    cache_key = f"solar-roof-insight:{cache_digest}"
    cached = cache.get(cache_key)
    if cached:
        cached["location"]["address"] = address
        return Response(cached)

    try:
        solar_response = requests.get(
            "https://solar.googleapis.com/v1/buildingInsights:findClosest",
            params={
                "location.latitude": latitude,
                "location.longitude": longitude,
                "requiredQuality": "BASE",
                "key": api_key,
            }, timeout=15,
        )
        if solar_response.status_code == 404:
            return Response({"available": False, "reason": "coverage_unavailable", "location": {"address": address}})
        solar_response.raise_for_status()
        payload = solar_response.json()
    except requests.RequestException:
        logger.warning("Solar API rooftop request failed")
        return Response({"available": False, "reason": "provider_unavailable"})

    solar = payload.get("solarPotential", {})
    roof_segments = []
    for segment in solar.get("roofSegmentStats", []):
        stats = segment.get("stats", {})
        quantiles = stats.get("sunshineQuantiles", [])
        roof_segments.append({
            "areaSquareMeters": stats.get("areaMeters2", 0),
            "pitchDegrees": segment.get("pitchDegrees", 0),
            "azimuthDegrees": segment.get("azimuthDegrees", 0),
            "sunshineMedian": quantiles[len(quantiles) // 2] if quantiles else 0,
        })

    result = {
        "available": True,
        "location": {
            "address": address,
            "latitude": payload.get("center", {}).get("latitude", latitude),
            "longitude": payload.get("center", {}).get("longitude", longitude),
            "regionCode": payload.get("regionCode", ""),
            "imageryQuality": payload.get("imageryQuality", ""),
            "imageryDate": payload.get("imageryDate", {}),
        },
        "solarPotential": {
            "maxArrayPanelsCount": solar.get("maxArrayPanelsCount", 0),
            "panelCapacityWatts": solar.get("panelCapacityWatts", 0),
            "maxArrayAreaSquareMeters": solar.get("maxArrayAreaMeters2", 0),
            "maxSunshineHoursPerYear": solar.get("maxSunshineHoursPerYear", 0),
            "roofSegments": roof_segments,
            "configurations": [
                {"panelsCount": config.get("panelsCount", 0), "yearlyEnergyKwh": config.get("yearlyEnergyDcKwh", 0)}
                for config in solar.get("solarPanelConfigs", [])
            ],
        },
    }
    cache.set(cache_key, result, 60 * 60 * 24 * 7)
    return Response(result)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_order(request):
    user = request.user
    amount = request.data.get("amount")
    price = request.data.get("price")
    order_type = request.data.get("order_type")

    try:
        amount = float(amount)
        price = float(price)
    except (TypeError, ValueError):
        return Response({"error": "Amount and price must be valid numbers."}, status=status.HTTP_400_BAD_REQUEST)
    if amount <= 0 or price <= 0 or order_type not in {"sell", "buy"}:
        return Response({"error": "Choose a valid order type, amount, and price greater than zero."}, status=status.HTTP_400_BAD_REQUEST)

    order = EnergyOrder.objects.create(
        user=user,
        amount=amount,
        price=price,
        order_type=order_type,
        renewable_type="Solar"
    )

    return Response({"message": "Order created", "order_id": order.id})


@api_view(['GET'])
def get_offers(request):
    offers = EnergyOrder.objects.filter(is_active=True, order_type="sell").select_related("user").order_by("price", "created_at")
    serializer = EnergyOrderSerializer(offers, many=True)
    return Response(serializer.data)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def execute_trade(request, order_id):
    try:
        requested_amount = float(request.data.get("amount"))
    except (TypeError, ValueError):
        return Response({"error": "Enter a valid purchase amount."}, status=status.HTTP_400_BAD_REQUEST)
    if requested_amount <= 0:
        return Response({"error": "Purchase amount must be greater than zero."}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        try:
            order = EnergyOrder.objects.select_for_update().get(id=order_id, is_active=True, order_type="sell")
        except EnergyOrder.DoesNotExist:
            return Response({"error": "This offer is no longer available."}, status=status.HTTP_404_NOT_FOUND)
        if order.user_id == request.user.id:
            return Response({"error": "You cannot buy your own offer."}, status=status.HTTP_400_BAD_REQUEST)
        if requested_amount > order.amount:
            return Response({"error": "Purchase amount exceeds the available offer."}, status=status.HTTP_400_BAD_REQUEST)

        trade = EnergyTransaction.objects.create(
            order=order,
            buyer=request.user,
            seller=order.user,
            amount=requested_amount,
            price=order.price,
            total=round(requested_amount * order.price, 2),
        )
        order.amount = round(order.amount - requested_amount, 6)
        if order.amount <= 0.000001:
            order.amount = 0
            order.is_active = False
        order.save(update_fields=["amount", "is_active"])
    return Response({"message": "Trade recorded successfully.", "transaction": EnergyTransactionSerializer(trade, context={"request": request}).data}, status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_transactions(request):
    trades = EnergyTransaction.objects.filter(Q(buyer=request.user) | Q(seller=request.user)).select_related("buyer", "seller", "order")
    return Response(EnergyTransactionSerializer(trades, many=True, context={"request": request}).data)





@api_view(["POST"])
@permission_classes([IsAuthenticated])
def register_device(request):
    try:
        token = uuid.uuid4().hex
        device = Device.objects.create(
            user=request.user,
            name=request.data.get("name", f"{request.user.first_name}'s Inverter"),
            token=token,
            serial_number=request.data.get("serial_number"),
            location=request.data.get("location"),
            capacity_kw=request.data.get("capacity_kw") or None,
            installation_date=request.data.get("installation_date") or None,
            manufacturer=request.data.get("manufacturer"),
            description=request.data.get("description")
        )
        return Response({"message": "Device registered successfully", "device_id": device.id})
    except IntegrityError:
        return Response({"error": "Serial number already registered"}, status=400)
    except Exception as e:
        return Response({"error": str(e)}, status=400)
