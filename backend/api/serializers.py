from rest_framework import serializers

from . import models as m


class CargoLine(serializers.Serializer):
    goods = serializers.IntegerField(source='goods_id')
    pallet_type = serializers.ChoiceField(['EUR', 'IND', 'MIX'])
    pallets = serializers.IntegerField(min_value=1, max_value=66, source='pallet_count')


class Cargo(serializers.Serializer):
    direction = serializers.ChoiceField(['loading', 'unloading'])
    cargo = CargoLine(many=True, allow_empty=False, max_length=10)


class SlotSearch(Cargo):
    date = serializers.DateField()


class BookingRequest(Cargo):
    start = serializers.DateTimeField()
    vehicle = serializers.IntegerField()
    driver = serializers.IntegerField()


class Delay(serializers.Serializer):
    new_time = serializers.DateTimeField()


class CameraEvent(serializers.Serializer):
    type = serializers.ChoiceField(['entry', 'exit', 'docked', 'undocked'])
    plate = serializers.CharField(max_length=15)
    confidence = serializers.DecimalField(max_digits=3, decimal_places=2, min_value=0, max_value=1, default=1)
    time = serializers.DateTimeField(required=False)
    photo_url = serializers.URLField(max_length=300, required=False)


class Gate(serializers.Serializer):
    plate = serializers.CharField(max_length=15)
    type = serializers.ChoiceField(['entry', 'exit'])


class OperationEnd(serializers.Serializer):
    pallets = serializers.IntegerField(min_value=0, max_value=66)
    damages = serializers.IntegerField(min_value=0, max_value=66, default=0)
    breakdown = serializers.BooleanField(default=False)


class Downtime(serializers.Serializer):
    reason = serializers.CharField(max_length=20)
    minutes = serializers.IntegerField(min_value=1, max_value=240)


class Vehicle(serializers.ModelSerializer):
    plate = serializers.RegexField(r'^[A-Z0-9 -]{4,15}$')
    cold = serializers.BooleanField(default=False)

    class Meta:
        model = m.Vehicle
        fields = ['id', 'plate', 'cold']


class Driver(serializers.ModelSerializer):
    name = serializers.CharField(source='full_name', max_length=100)
    phone = serializers.RegexField(r'^\+?[0-9 ]{7,19}$')

    class Meta:
        model = m.Driver
        fields = ['id', 'name', 'phone']


class Dock(serializers.ModelSerializer):
    number = serializers.CharField(max_length=10)
    cold = serializers.BooleanField()
    active = serializers.BooleanField()

    class Meta:
        model = m.Dock
        fields = ['id', 'number', 'cold', 'active']


class Centre(serializers.ModelSerializer):
    name = serializers.CharField(read_only=True)
    address = serializers.CharField(read_only=True)
    opens = serializers.TimeField(source='opens_at')
    closes = serializers.TimeField(source='closes_at')
    buffer = serializers.IntegerField(source='buffer_percent', min_value=0, max_value=100)

    class Meta:
        model = m.Centre
        fields = ['id', 'name', 'address', 'opens', 'closes', 'buffer']


class NewUser(serializers.Serializer):
    email = serializers.EmailField(max_length=120)
    role = serializers.ChoiceField(['admin', 'manager', 'dispatcher', 'security', 'team_leader', 'forwarder', 'driver'])
    organisation = serializers.IntegerField()
    password = serializers.CharField(min_length=10, max_length=128)
