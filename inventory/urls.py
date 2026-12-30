from rest_framework.routers import DefaultRouter

from .views import ProductViewSet, StockReceiptViewSet

router = DefaultRouter()
router.register('products', ProductViewSet, basename='product')
router.register('stock-receipts', StockReceiptViewSet, basename='stock-receipt')

urlpatterns = router.urls
