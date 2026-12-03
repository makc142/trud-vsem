from django.contrib import admin
from django.urls import path
from django.contrib.sitemaps.views import sitemap
from market.sitemaps import StaticSitemap, CitySitemap, CategorySitemap, ListingSitemap, CandidateSitemap, EmployerSitemap
from market import views
sitemaps={'static':StaticSitemap,'cities':CitySitemap,'categories':CategorySitemap,'listings':ListingSitemap,'candidates':CandidateSitemap,'employers':EmployerSitemap}

urlpatterns = [path('sitemap.xml',sitemap,{'sitemaps':sitemaps},name='sitemap'),path('robots.txt',views.robots_txt,name='robots_txt'),
 path('admin/metrics/', views.admin_metrics, name='admin_metrics'), path('admin/', admin.site.urls), path('health/', views.health, name='health'), path('', views.home, name='home'),
 path('catalog/', views.catalog, name='catalog'), path('catalog/<path:category_path>/', views.category_path_page, name='category_path'), path('api/professions/', views.profession_suggestions, name='profession_suggestions'), path('region/select/', views.select_region, name='select_region'), path('region/detect/', views.detect_city, name='detect_city'), path('city/<str:slug>/', views.city_page, name='city'), path('category/<slug:slug>/', views.category_page, name='category'),
 path('listing/<int:pk>/', views.listing_detail, name='listing_detail'), path('listing/<int:pk>/report/', views.report_listing, name='report_listing'), path('create/', views.create_listing, name='create_listing'),
 path('employer/<int:user_id>/', views.employer_profile, name='employer_profile'),
 path('dashboard/', views.dashboard, name='dashboard'), path('notifications/', views.my_notifications, name='my_notifications'), path('notifications/<int:notification_id>/', views.open_notification, name='open_notification'), path('notifications/read-all/', views.mark_notifications_read, name='mark_notifications_read'), path('favorites/', views.my_favorites, name='my_favorites'), path('favorites/<int:listing_id>/toggle/', views.toggle_favorite, name='toggle_favorite'), path('messages/', views.my_messages, name='my_messages'), path('messages/<int:application_id>/', views.application_conversation, name='application_conversation'), path('application/<int:application_id>/review/', views.submit_review, name='submit_review'), path('candidates/', views.candidate_directory, name='candidate_directory'), path('profile/candidate/edit/', views.edit_candidate_profile, name='edit_candidate_profile'), path('candidate/<int:user_id>/', views.candidate_profile, name='candidate_profile'), path('register/', views.register, name='register'),
 path('login/', views.login_view, name='login'), path('logout/', views.logout_view, name='logout'),
 path('legal/terms/', views.terms, name='terms'), path('legal/privacy/', views.privacy, name='privacy'),
 path('pricing/', views.pricing, name='pricing'), path('payment/<int:payment_id>/start/', views.start_payment, name='start_payment'), path('payment/<int:payment_id>/', views.payment_status, name='payment_status'), path('payment/<int:payment_id>/return/', views.payment_return, name='payment_return'), path('payments/yookassa/webhook/', views.yookassa_webhook, name='yookassa_webhook'), path('go/<int:pk>/', views.go_referral, name='go_referral'), path('listing/<int:pk>/comment/', views.add_comment, name='add_comment'),
 path('listing/<int:pk>/publish/', views.publish_listing, name='publish_listing'), path('listing/<int:pk>/apply/', views.apply_to_listing, name='apply_to_listing'), path('application/<int:application_id>/status/', views.update_application_status, name='update_application_status'),
]
