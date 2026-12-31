from rest_framework.routers import DefaultRouter

from .views import PaymentReminderViewSet

router = DefaultRouter()
router.register('reminders', PaymentReminderViewSet, basename='reminder')

urlpatterns = router.urls
