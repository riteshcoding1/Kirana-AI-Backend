from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/auth/', include('accounts.urls')),
    path('api/', include('inventory.urls')),
    path('api/', include('billing.urls')),
    path('api/', include('reminders.urls')),
    path('api/assistant/', include('assistant.urls')),
]
