from django.urls import path

from . import user_admin, views


urlpatterns = [
    path('accounts/list/', views.AccountListView.as_view(), name='account_list'),
    path('accounts/edit/', views.account_edit, name='account_edit'),
    path('invite/<str:token>/', views.invite_accept, name='invite_accept'),
    path('users/', user_admin.user_list, name='user_list'),
    path('users/invite/', user_admin.invite_create, name='invite_create'),
    path('users/invites/<int:pk>/cancel/', user_admin.invite_cancel, name='invite_cancel'),
    path('users/<int:pk>/reset-mfa/', user_admin.user_reset_mfa, name='user_reset_mfa'),
    path('mfa/setup/', views.mfa_setup, name='mfa_setup'),
    path('mfa/verify/', views.mfa_verify, name='mfa_verify'),
    path('accounts/password/', views.PasswordChangeView.as_view(), name='password_change'),
    path('accounts/password/done/', views.PasswordChangeDoneView.as_view(), name='password_change_done'),
]
