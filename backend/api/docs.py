from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers as f

from . import account, serializers as s


class TokenScheme(OpenApiAuthenticationExtension):
    target_class = 'api.authentication.TokenAuthentication'
    name = 'token'

    def get_security_definition(self, auto_schema):
        return {'type': 'http', 'scheme': 'bearer', 'bearerFormat': 'JWT'}


def body(name, **fields):
    return inline_serializer(name, fields)


def query(**names):
    return [OpenApiParameter(n, t, required=False) for n, t in names.items()]


TAGS = {'auth': 'Login', 'slots': 'Bookings', 'bookings': 'Bookings', 'my-slot': 'Bookings', 'penalties': 'Bookings',
        'dictionaries': 'Carrier data', 'vehicles': 'Carrier data', 'drivers': 'Carrier data', 'yard': 'Yard & docks',
        'gate': 'Yard & docks', 'camera-events': 'Yard & docks', 'tablet': 'Dock tablet', 'operations': 'Dock tablet',
        'team-stats': 'Dock tablet', 'reports': 'Reports', 'admin': 'Administration', 'demo': 'Simulation'}
MONTH = query(month=OpenApiTypes.STR)
OPERATIONS = {
    'auth/login/': {'post': ('Sign in, returns the access token', account.LoginData)},
    'auth/refresh/': {'post': ('New access token from the cookie', None)},
    'auth/logout/': {'post': ('Sign out', None)},
    'auth/2fa/': {'post': ('Create a two-factor secret', None), 'put': ('Turn on two-factor login', body('Code', code=f.CharField()))},
    'dictionaries/': {'get': ('Goods, pallet types, docks, downtime reasons', None)},
    'slots/': {'post': ('Free slots for the cargo', s.SlotSearch)},
    'bookings/': {'get': ('List of bookings', None, query(page=int, q=str, status=str, date=OpenApiTypes.DATE)),
                  'post': ('Book a slot', s.BookingRequest)},
    'bookings/<int:pk>/': {'get': ('Booking with its status history', None)},
    'bookings/<int:pk>/status/': {'get': ('Booking status', None)},
    'bookings/<int:pk>/delay/': {'post': ('Report a delay and rebook', s.Delay)},
    'bookings/<int:pk>/dock/': {'post': ('Change the dock, empty = automatic', body('DockChoice', dock=f.IntegerField(required=False)))},
    'my-slot/': {'get': ('Slot of the signed-in driver', None)},
    'penalties/': {'get': ('Penalties', None)},
    'yard/': {'get': ('Docks, waiting trucks and alerts', None)},
    'gate/': {'get': ('Expected trucks and camera readings', None), 'post': ('Confirm entry or exit manually', s.Gate)},
    'camera-events/': {'post': ('Event from a camera (X-Api-Key header)', s.CameraEvent,
                                [OpenApiParameter('X-Api-Key', str, OpenApiParameter.HEADER, required=True)])},
    'tablet/': {'get': ('Current truck at the dock', None, query(dock=str))},
    'operations/': {'post': ('Start the operation', body('OperationStart', booking=f.IntegerField()))},
    'operations/<int:pk>/': {'patch': ('Finish the operation', s.OperationEnd)},
    'operations/<int:pk>/downtime/': {'post': ('Report a downtime', s.Downtime)},
    'team-stats/': {'get': ('Team coefficients by month', None)},
    'reports/dashboard/': {'get': ('Manager dashboard', None, MONTH)},
    'reports/monthly/': {'get': ('Monthly report', None, MONTH)},
    'reports/monthly.pdf': {'get': ('Monthly report as PDF', None, MONTH)},
    'reports/teams/': {'get': ('Team report', None, MONTH)},
    'reports/send/': {'post': ('Send the monthly report by e-mail', body('ReportMonth', month=f.CharField(required=False)))},
    'reports/carriers/': {'get': ('Carrier report', None, MONTH)},
    'reports/model/': {'get': ('Time model', None), 'post': ('Recalculate the time model', None)},
    'reports/export.csv': {'get': ('Export to CSV', None, MONTH)},
    'vehicles/': {'get': ('Own vehicles', None), 'post': ('Add a vehicle', None)},
    'vehicles/<int:pk>/': {'patch': ('Change a vehicle', None)},
    'drivers/': {'get': ('Own drivers', None), 'post': ('Add a driver', None)},
    'drivers/<int:pk>/': {'patch': ('Change a driver', None)},
    'admin/config/': {'get': ('Opening hours, buffer, limits', None), 'patch': ('Change the configuration', f.DictField())},
    'admin/docks/<int:pk>/': {'patch': ('Change a dock', s.Dock)},
    'admin/cameras/': {'get': ('Cameras', None), 'post': ('New API key', body('CameraId', id=f.IntegerField())),
                       'patch': ('Turn a camera on or off', body('CameraState', id=f.IntegerField(), active=f.BooleanField()))},
    'admin/users/': {'get': ('Users', None), 'post': ('Create a user', s.NewUser),
                     'patch': ('Turn an account on or off', body('UserState', id=f.IntegerField(), active=f.BooleanField()))},
    'admin/import/': {'post': ('Import history from CSV or Excel', body('HistoryFile', file=f.FileField()))},
    'admin/shifts/': {'get': ('Team schedule', None, query(date=OpenApiTypes.DATE)),
                      'patch': ('Change the team at a dock', body('ShiftChange', dock_id=f.IntegerField(), date=f.DateField(),
                                                                 shift=f.IntegerField(), team=f.IntegerField()))},
    'admin/dictionaries/': {'get': ('Goods', None), 'patch': ('Change the initial time', body('GoodsTime', id=f.IntegerField(), minutes=f.FloatField()))},
    'admin/audit/': {'get': ('Audit log', None)},
    'demo/clock/': {'get': ('Simulation clock', None)},
    'demo/step/': {'post': ('Move the simulation forward', body('Step', minutes=f.IntegerField()))},
}


def describe(patterns):
    for p in patterns:
        route = str(p.pattern)
        view = getattr(p.callback, 'cls', None) or getattr(p.callback, 'view_class', None)
        if not route.startswith('api/') or view is None or route in ('api/schema/', 'api/docs/'):
            continue
        tag = TAGS[route.split('/')[1]]
        known = OPERATIONS.get(route[4:], {})
        methods = getattr(p.callback, 'actions', None) or {m: m for m in ('get', 'post', 'put', 'patch', 'delete')}
        for method, name in methods.items():
            if not hasattr(view, name):
                continue
            summary, request, parameters = (*known.get(method, (None, None)), None)[:3]
            options = {'tags': [tag], 'summary': summary}
            if not hasattr(view, 'queryset'):
                options.update(request=request, responses=OpenApiTypes.OBJECT)
            setattr(view, name, extend_schema(parameters=parameters, **options)(getattr(view, name)))
