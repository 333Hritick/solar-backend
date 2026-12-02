from rest_framework import serializers
from .models import QuoteRequest, Profile, EnergyOrder, EnergyTransaction


class QuoteRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuoteRequest
        fields = [
            'name',
            'email',
            'phone',
            'district',
            'monthlyBill',
            'rooftopArea',
            'message'
        ]


class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = Profile
        fields = ['phone', 'address', 'accounttype']


class EnergyOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = EnergyOrder
        fields = "__all__"


class EnergyTransactionSerializer(serializers.ModelSerializer):
    buyer_name = serializers.CharField(source="buyer.username", read_only=True)
    seller_name = serializers.CharField(source="seller.username", read_only=True)
    direction = serializers.SerializerMethodField()

    def get_direction(self, obj):
        request = self.context.get("request")
        return "buy" if request and obj.buyer_id == request.user.id else "sell"

    class Meta:
        model = EnergyTransaction
        fields = ["id", "order", "buyer", "buyer_name", "seller", "seller_name", "direction", "amount", "price", "total", "created_at"]
