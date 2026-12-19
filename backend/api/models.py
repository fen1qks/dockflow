from django.db import models


class BaseTable(models.Model):
    class Meta:
        abstract = True
        managed = False


class Organisation(BaseTable):
    name = models.CharField(max_length=120)
    tax_id = models.CharField(max_length=20)
    country_code = models.CharField(max_length=2)
    kind = models.CharField(max_length=12)

    class Meta(BaseTable.Meta):
        db_table = 'organisations'


class Goods(BaseTable):
    name = models.CharField(max_length=60)
    cold = models.BooleanField()
    default_min_per_pallet = models.DecimalField(max_digits=4, decimal_places=2)

    class Meta(BaseTable.Meta):
        db_table = 'goods'


class Centre(BaseTable):
    name = models.CharField(max_length=120)
    address = models.CharField(max_length=200)
    opens_at = models.TimeField()
    closes_at = models.TimeField()
    buffer_percent = models.SmallIntegerField()

    class Meta(BaseTable.Meta):
        db_table = 'centres'


class Dock(BaseTable):
    centre = models.ForeignKey(Centre, models.DO_NOTHING)
    number = models.CharField(max_length=10)
    cold = models.BooleanField()
    active = models.BooleanField()

    class Meta(BaseTable.Meta):
        db_table = 'docks'


class Camera(BaseTable):
    centre = models.ForeignKey(Centre, models.DO_NOTHING)
    dock = models.ForeignKey(Dock, models.DO_NOTHING, null=True)
    kind = models.CharField(max_length=6)
    api_key_hash = models.CharField(max_length=128)
    active = models.BooleanField()

    class Meta(BaseTable.Meta):
        db_table = 'cameras'


class UserAccount(BaseTable):
    organisation = models.ForeignKey(Organisation, models.DO_NOTHING)
    keycloak_id = models.UUIDField()
    email = models.EmailField(max_length=120)
    role = models.CharField(max_length=12)
    active = models.BooleanField()

    class Meta(BaseTable.Meta):
        db_table = 'users'


class Vehicle(BaseTable):
    carrier = models.ForeignKey(Organisation, models.DO_NOTHING)
    plate = models.CharField(max_length=15)
    cold = models.BooleanField()

    class Meta(BaseTable.Meta):
        db_table = 'vehicles'


class Driver(BaseTable):
    carrier = models.ForeignKey(Organisation, models.DO_NOTHING)
    full_name = models.CharField(max_length=100)
    phone = models.CharField(max_length=20)

    class Meta(BaseTable.Meta):
        db_table = 'drivers'
