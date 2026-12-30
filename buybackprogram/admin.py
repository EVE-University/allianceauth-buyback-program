from django.contrib import admin
from django.db.models import Exists, OuterRef

from .models import (
    Contract,
    Faq,
    HangarContainer,
    HangarDivision,
    HangarStock,
    Location,
    Owner,
    Program,
    ReverseProgram,
    ReverseTracking,
    ReverseTrackingItem,
    StaticItemPrice,
)

# Register your models here.


class ProgramAdmin(admin.ModelAdmin):
    model = Program

    list_display = (
        "owner",
        "_location",
        "is_corporation",
        "hauling_fuel_cost",
        "tax",
        "refining_rate",
        "price_dencity_modifier",
        "allow_all_items",
        "use_refined_value",
        "use_compressed_value",
        "use_raw_ore_value",
        "allow_unpacked_items",
    )

    @classmethod
    def _location(cls, obj):
        names = [x.name for x in obj.location.all().order_by("name")]

        if names:
            return ", ".join(names)
        else:
            return None

    _location.short_description = "Location"
    _location.admin_order_field = "location__name"


class FaqAdmin(admin.ModelAdmin):
    model = Program

    list_display = (
        "header",
        "body",
    )


class ContractTypeFilter(admin.SimpleListFilter):
    title = "contract type"
    parameter_name = "contract_type"

    def lookups(self, request, model_admin):
        return (
            ("reverse", "Reverse buyback"),
            ("normal", "Normal buyback"),
        )

    def queryset(self, request, queryset):
        if self.value() == "reverse":
            return queryset.filter(reversetracking__isnull=False).distinct()
        if self.value() == "normal":
            return queryset.filter(reversetracking__isnull=True)
        return None


@admin.register(Contract)
class ContractAdmin(admin.ModelAdmin):
    list_display = (
        "contract_id",
        "status",
        "price",
        "date_issued",
        "location_name",
        "_is_reverse",
        "no_tracking",
    )
    list_filter = (ContractTypeFilter, "status")
    search_fields = ("contract_id", "title", "location_name")

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(
                is_reverse=Exists(
                    ReverseTracking.objects.filter(contract=OuterRef("pk"))
                )
            )
        )

    @admin.display(description="Reverse", boolean=True, ordering="is_reverse")
    def _is_reverse(self, obj):
        return obj.is_reverse


@admin.register(StaticItemPrice)
class StaticItemPriceAdmin(admin.ModelAdmin):
    list_display = ("program", "eve_type", "price")
    search_fields = ("program__name", "eve_type__name")


@admin.register(ReverseProgram)
class ReverseProgramAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "owner",
        "is_corporation",
        "stock_source",
        "price_type",
        "markup",
        "is_public",
    )
    list_filter = ("stock_source",)
    search_fields = ("name",)
    filter_horizontal = ("containers",)


class ReverseTrackingItemInline(admin.TabularInline):
    model = ReverseTrackingItem
    extra = 0
    raw_id_fields = ("eve_type",)


@admin.register(ReverseTracking)
class ReverseTrackingAdmin(admin.ModelAdmin):
    list_display = (
        "tracking_number",
        "program",
        "issuer_user",
        "net_price",
        "created_at",
        "_contract_status",
    )
    list_filter = (("contract", admin.EmptyFieldListFilter), "program")
    search_fields = ("tracking_number",)
    inlines = [ReverseTrackingItemInline]

    @admin.display(description="Contract status")
    def _contract_status(self, obj):
        if obj.contract is None:
            return "unlinked"
        return obj.contract.status


@admin.register(HangarStock)
class HangarStockAdmin(admin.ModelAdmin):
    list_display = ("program", "eve_type", "quantity", "updated_at")
    search_fields = ("program__name", "eve_type__name")
    raw_id_fields = ("eve_type",)


@admin.register(HangarDivision)
class HangarDivisionAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "division_id", "location_flag", "updated_at")
    search_fields = ("name",)
    list_filter = ("owner",)


@admin.register(HangarContainer)
class HangarContainerAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "type_name",
        "owner",
        "item_id",
        "structure_id",
        "location_flag",
        "updated_at",
    )
    search_fields = ("name", "item_id")
    list_filter = ("owner", "location_flag")


admin.site.register(Program, ProgramAdmin)

admin.site.register(Owner)

admin.site.register(Location)

admin.site.register(Faq, FaqAdmin)
