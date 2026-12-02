# solarapp/utils/email.py
from django.core.mail import send_mail
from django.conf import settings

def send_confirmation_email(to_email, name):
    subject = "MAC Solar - Consultation Request Received"
    message = f"""
    Hello {name},

    ✅ Thank you for submitting your solar consultation request.
    Our team will contact you within 24 hours.

    - MAC Solar Team
    """
    send_mail(
        subject,
        message,
        settings.DEFAULT_FROM_EMAIL,
        [to_email],
        fail_silently=False,
    )
