from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.urls import path, re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerSplitView

from api import account, docs, views_admin as admin, views_yard as yard, views_carrier as carrier, views_reports as reports


def page(request, *args):
    file = settings.FRONTEND / 'index.html'
    if request.path.startswith('/api/'):
        return JsonResponse({'detail': 'Not found'}, status=404)
    if not file.exists():
        return HttpResponse('Run "npm run build" in the frontend directory', status=503)
    return HttpResponse(file.read_bytes(), content_type='text/html; charset=utf-8')


items, detail = {'get': 'list', 'post': 'create'}, {'patch': 'partial_update'}
urlpatterns = [
    path('api/auth/login/', account.Login.as_view()),
    path('api/auth/refresh/', account.Refresh.as_view()),
    path('api/auth/logout/', account.Logout.as_view()),
    path('api/auth/2fa/', account.TwoFactor.as_view()),
    path('api/dictionaries/', carrier.Dictionaries.as_view()),
    path('api/slots/', carrier.FreeSlots.as_view()),
    path('api/bookings/', carrier.Bookings.as_view()),
    path('api/bookings/<int:pk>/', carrier.Booking.as_view()),
    path('api/bookings/<int:pk>/status/', carrier.Status.as_view()),
    path('api/bookings/<int:pk>/delay/', carrier.DelayReport.as_view()),
    path('api/bookings/<int:pk>/dock/', yard.DockChange.as_view()),
    path('api/my-slot/', carrier.MySlot.as_view()),
    path('api/penalties/', carrier.Penalties.as_view()),
    path('api/vehicles/', carrier.Vehicles.as_view(items)),
    path('api/vehicles/<int:pk>/', carrier.Vehicles.as_view(detail)),
    path('api/drivers/', carrier.Drivers.as_view(items)),
    path('api/drivers/<int:pk>/', carrier.Drivers.as_view(detail)),
    path('api/yard/', yard.Yard.as_view()),
    path('api/gate/', yard.Gate.as_view()),
    path('api/camera-events/', yard.CameraEvents.as_view()),
    path('api/tablet/', yard.Tablet.as_view()),
    path('api/operations/', yard.Operations.as_view()),
    path('api/operations/<int:pk>/', yard.Operation.as_view()),
    path('api/operations/<int:pk>/downtime/', yard.Downtimes.as_view()),
    path('api/team-stats/', yard.TeamStats.as_view()),
    path('api/reports/dashboard/', reports.Dashboard.as_view()),
    path('api/reports/monthly/', reports.MonthlyReport.as_view()),
    path('api/reports/monthly.pdf', reports.MonthlyPdf.as_view()),
    path('api/reports/send/', reports.SendReport.as_view()),
    path('api/reports/teams/', reports.TeamsReport.as_view()),
    path('api/reports/carriers/', reports.CarriersReport.as_view()),
    path('api/reports/model/', reports.TimeModel.as_view()),
    path('api/reports/export.csv', reports.ExportCsv.as_view()),
    path('api/admin/config/', admin.Configuration.as_view()),
    path('api/admin/docks/<int:pk>/', admin.DockAdmin.as_view()),
    path('api/admin/cameras/', admin.Cameras.as_view()),
    path('api/admin/users/', admin.Users.as_view()),
    path('api/admin/import/', admin.HistoryImport.as_view()),
    path('api/admin/shifts/', admin.Shifts.as_view()),
    path('api/admin/dictionaries/', admin.DictionaryAdmin.as_view()),
    path('api/admin/audit/', admin.Audit.as_view()),
    path('api/demo/clock/', yard.Clock.as_view()),
    path('api/demo/step/', yard.SimulationStep.as_view()),
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerSplitView.as_view(url_name='schema')),
    re_path(r'^.*$', page),
]
docs.describe(urlpatterns)
