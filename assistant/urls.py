from django.urls import path

from . import views

urlpatterns = [
    path('assistant/', views.AssistantHomeView.as_view(), name='assistant_home'),
    path(
        'assistant/connections/<int:pk>/revoke/',
        views.assistant_connection_revoke,
        name='assistant_connection_revoke',
    ),
]
