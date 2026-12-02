from django.urls import path

from ai.views import GenerateImageView, UsageView

app_name = "ai"

urlpatterns = [
    path("generate", GenerateImageView.as_view(), name="generate"),
    path("usage", UsageView.as_view(), name="usage"),
]
