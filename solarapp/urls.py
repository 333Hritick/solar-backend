from django.urls import path
from .views import (
    create_quote, register_user, calculate_emi,
    user_profile, energypredict, create_order, get_offers,
    execute_trade, register_device, post_production, mydata, get_transactions,
    solar_roof_insights
)

urlpatterns = [
    path('quote/', create_quote),
    path('calculate_emi/', calculate_emi),
    path('register/', register_user),
    path("profile/", user_profile),
    path("energypredict/", energypredict),
    path("createorder/", create_order),
    path("offers/", get_offers),
    path("buy/<int:order_id>/", execute_trade),
    path("transactions/", get_transactions),
    path("solar/roof-insights/", solar_roof_insights),
    path("device/register/", register_device),   # ✅ final route
    path("production/", post_production),
    path("mydata/", mydata),
]
