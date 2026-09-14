import requests
from bs4 import BeautifulSoup
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from celery import shared_task
from django.utils import timezone
from .models import Notification

@shared_task(name="fetch_mnre_updates_task")
def fetch_mnre_updates_task():
    url = "https://mnre.gov.in/public-notices"
    response = requests.get(url, timeout=10)
    soup = BeautifulSoup(response.text, "html.parser")

    notices = []
    for cell in soup.select('table.data-table-1 td[data-th="Title"]'):
        title = cell.get_text(strip=True)
        if any(word in title.lower() for word in ["solar", "rooftop", "surya ghar", "subsidy", "pv"]):
            notices.append({
                "title": title,
                "content": "Fetched from MNRE Public Notices page",
                "source": "MNRE"
            })

    channel_layer = get_channel_layer()

    for n in notices[:5]:
        notif = Notification.objects.create(
            title=n["title"],
            content=n["content"],
            source=n["source"],
            published_at=timezone.now()
        )

        print("Broadcasting:", notif.title)

        async_to_sync(channel_layer.group_send)(
            "notifications",
            {
                "type": "new_notification",
                "title": notif.title,
                "content": notif.content,
                "source": notif.source,
                "published_at": notif.published_at.isoformat(),
            }
        )
