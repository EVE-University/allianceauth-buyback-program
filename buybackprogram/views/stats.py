import json
import os
from datetime import datetime

from django.conf import settings
from django.contrib.auth.decorators import (
    login_required,
    permission_required,
    user_passes_test,
)
from django.db.models import Prefetch, Q
from django.shortcuts import redirect, render
from django.utils import timezone
from eveuniverse.models import EveEntity

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.services.hooks import get_extension_logger

from buybackprogram.app_settings import (
    BUYBACKPROGRAM_RESTRICT_TRACKING_DETAILS,
    BUYBACKPROGRAM_TRACK_PREFILL_CONTRACTS,
    BUYBACKPROGRAM_UNUSED_TRACKING_PURGE_LIMIT,
)
from buybackprogram.notes import (
    note_missing_from_contract,
    note_missing_from_tracking,
    note_quantity_missing_from_contract,
    note_quantity_missing_from_tracking,
)
from buybackprogram.utils import (
    can_manage_program_test,
    can_see_all_stats_test,
    can_see_performance_test,
    messages_plus,
)

from ..models import (
    Contract,
    ContractItem,
    ContractNotification,
    Program,
    ReverseProgram,
    ReverseTracking,
    ReverseTrackingItem,
    Tracking,
    TrackingItem,
)

logger = get_extension_logger(__name__)


@login_required
@permission_required("buybackprogram.basic_access")
def my_stats(request):
    # List for valid contracts to be displayed
    valid_contracts = []
    contract_notes = []

    # Tracker values
    values = {
        "outstanding": 0,
        "finished": 0,
        "outstanding_count": 0,
        "finished_count": 0,
    }

    # Request user owned characters
    characters = CharacterOwnership.objects.filter(user=request.user).values_list(
        "character__character_id", flat=True
    )

    # Get all tracking objects that have a linked contract to them for the user
    tracking_numbers = (
        Tracking.objects.filter(contract__isnull=False)
        .filter(contract__issuer_id__in=characters)
        .filter(contract__date_expired__gte=timezone.now())
        .prefetch_related("contract")
    )

    # Loop tracking objects to see if we have any contracts
    for tracking in tracking_numbers:
        # Get notes for this contract
        tracking.contract.notes = ContractNotification.objects.filter(
            contract=tracking.contract
        )

        # Walk the tracker values for contracts
        if tracking.contract.status == "outstanding":
            values["outstanding"] += tracking.contract.price
            values["outstanding_count"] += 1
        if tracking.contract.status == "finished":
            values["finished"] += tracking.contract.price
            values["finished_count"] += 1

        # Get the name for the issuer
        tracking.contract.issuer_name = EveEntity.objects.resolve_name(
            tracking.contract.issuer_id
        )

        # Get the name for the assignee
        tracking.contract.assignee_name = EveEntity.objects.resolve_name(
            tracking.contract.assignee_id
        )

        # Add contract to the valid contract list
        valid_contracts.append(tracking)
        contract_notes.append(tracking.contract.notes)

    context = {
        "contracts": valid_contracts,
        "contract_notes": contract_notes,
        "values": values,
        "mine": True,
    }

    return render(request, "buybackprogram/stats.html", context)


@login_required
@permission_required("buybackprogram.basic_access")
def leaderboard(request, program_pk):
    program = Program.objects.filter(pk=program_pk).first()

    if program is None:
        messages_plus.error(request, "Program not found.")
        return redirect("buybackprogram:index")

    # Tracker values
    monthstats = {
        "users": {},  # monthly stats per user
        "userinfo": {},  # profile information per user
        "months": None,  # all months
    }
    # Get all tracking objects that have a linked contract to them for the user
    tracking_numbers = (
        Tracking.objects.filter(program_id=program_pk)
        .filter(contract__isnull=False)
        .prefetch_related("contract")
    )

    # Loop all tracking objects
    for tracking in tracking_numbers:
        # For finished contracts, gather more data
        if tracking.contract.status == "finished":
            month = datetime.strftime(tracking.contract.date_issued, "%Y-%m:%B %Y")
            if month not in monthstats["users"]:
                monthstats["users"][month] = {}  # User data per month

            # Collect ISK data per user
            user = tracking.contract.issuer_id
            if user not in monthstats["users"][month]:
                monthstats["users"][month][user] = [
                    0,  # contract total
                    0,  # donation total
                ]
            monthstats["users"][month][user][0] += float(tracking.contract.price)
            monthstats["users"][month][user][1] += float(tracking.donation)

            if user not in monthstats["userinfo"]:
                monthstats["userinfo"][user] = {
                    "name": EveEntity.objects.resolve_name(user),
                    "pic": f"https://images.evetech.net/characters/{user}/portrait?size=32",
                }

    monthstats["months"] = sorted(list(monthstats["users"].keys()))
    context = {
        "stats": json.dumps(monthstats),
        "program": program,
    }

    return render(request, "buybackprogram/leaderboards.html", context)


@login_required
@user_passes_test(can_see_performance_test)
def program_performance(request, program_pk):
    program = Program.objects.filter(pk=program_pk).first()

    if program is None:
        messages_plus.error(request, "Program not found.")
        return render(request, "buybackprogram/performance.html")

    static_path = os.path.join(settings.STATIC_ROOT, "buybackprogram/performance_data")

    filename = f"program_performance_{program_pk}.json"
    file_path = os.path.join(static_path, filename)

    try:
        # Try to open the file and load the JSON data
        with open(file_path, "r") as file:
            context = json.load(file)
    except FileNotFoundError:
        messages_plus.error(
            request,
            "Error: The performance data file is missing for this program. Please generate the report first.",
        )
        return render(
            request,
            "buybackprogram/performance.html",
        )

    return render(request, "buybackprogram/performance.html", context)


@login_required
@user_passes_test(can_manage_program_test)
def program_stats(request):
    # List for valid contracts to be displayed
    valid_contracts = []
    untracked_contracts = False

    # Tracker values
    values = {
        "outstanding": 0,
        "finished": 0,
        "outstanding_count": 0,
        "finished_count": 0,
        "untracked_count": 0,
    }

    # Request user owned characters
    characters = CharacterOwnership.objects.filter(user=request.user).values_list(
        "character__character_id", flat=True
    )

    # Request user owned corporations
    corporations = CharacterOwnership.objects.filter(user=request.user).values_list(
        "character__corporation_id", flat=True
    )

    # Get all tracking objects that have a linked contract to them for the user
    tracking_numbers = (
        Tracking.objects.filter(contract__isnull=False)
        .filter(
            Q(contract__assignee_id__in=characters)
            | Q(contract__assignee_id__in=corporations)
        )
        .filter(contract__date_expired__gte=timezone.now())
        .prefetch_related("contract")
    )

    # Loop tracking objects to see if we have any contracts
    for tracking in tracking_numbers:
        # Get notes for this contract
        tracking.contract.notes = ContractNotification.objects.filter(
            contract=tracking.contract
        )

        # Walk the tracker values for contracts
        if tracking.contract.status == "outstanding":
            values["outstanding"] += tracking.contract.price
            values["outstanding_count"] += 1
        if tracking.contract.status == "finished":
            values["finished"] += tracking.contract.price
            values["finished_count"] += 1

        # Get the name for the issuer
        tracking.contract.issuer_name = EveEntity.objects.resolve_name(
            tracking.contract.issuer_id
        )

        # Get the name for the assignee
        tracking.contract.assignee_name = EveEntity.objects.resolve_name(
            tracking.contract.assignee_id
        )

        # Add contract to the valid contract list
        valid_contracts.append(tracking)

    if BUYBACKPROGRAM_TRACK_PREFILL_CONTRACTS:
        # Get pending contracts that have no tracking assigned to them
        untracked_contracts = Contract.objects.filter(
            Q(assignee_id__in=characters) | Q(assignee_id__in=corporations)
        ).filter(no_tracking=True, status="outstanding")

        logger.debug("Got %s untracked contracts" % len(untracked_contracts))

        for contract in untracked_contracts:
            values["untracked_count"] += 1

            # Get notes for this contract
            contract.notes = ContractNotification.objects.filter(contract=contract)

            # Get the name for the issuer
            contract.issuer_name = EveEntity.objects.resolve_name(contract.issuer_id)

            # Get the name for the assignee
            contract.assignee_name = EveEntity.objects.resolve_name(
                contract.assignee_id
            )
    # Fetch programs that have a linked wallet
    funded_programs = (
        Program.objects.filter(
            owner__user=request.user,
            wallet__isnull=False,  # <--- This ensures we ONLY get active wallets
        )
        .select_related("wallet")
        .order_by("wallet__division_id", "name")
    )

    context = {
        "contracts": valid_contracts,
        "untracked_contracts": untracked_contracts,
        "values": values,
        "mine": True,
        "BUYBACKPROGRAM_TRACK_PREFILL_CONTRACTS": BUYBACKPROGRAM_TRACK_PREFILL_CONTRACTS,
        "funded_programs": funded_programs,
    }

    return render(request, "buybackprogram/stats.html", context)


@login_required
@user_passes_test(can_see_all_stats_test)
def program_stats_all(request):
    # List for valid contracts to be displayed
    valid_contracts = []

    untracked_contracts = False

    # Tracker values
    values = {
        "outstanding": 0,
        "finished": 0,
        "outstanding_count": 0,
        "finished_count": 0,
        "untracked_count": 0,
    }

    # Get all tracking objects that have a linked contract to them for the user
    tracking_numbers = (
        Tracking.objects.filter(contract__isnull=False)
        .filter(contract__date_expired__gte=timezone.now())
        .prefetch_related("contract")
    )

    # Loop tracking objects to see if we have any contracts
    for tracking in tracking_numbers:
        # Get notes for this contract
        tracking.contract.notes = ContractNotification.objects.filter(
            contract=tracking.contract
        )

        # Walk the tracker values for contracts
        if tracking.contract.status == "outstanding":
            values["outstanding"] += tracking.contract.price
            values["outstanding_count"] += 1
        if tracking.contract.status == "finished":
            values["finished"] += tracking.contract.price
            values["finished_count"] += 1

        # Get the name for the issuer
        tracking.contract.issuer_name = EveEntity.objects.resolve_name(
            tracking.contract.issuer_id
        )

        # Get the name for the assignee
        tracking.contract.assignee_name = EveEntity.objects.resolve_name(
            tracking.contract.assignee_id
        )

        valid_contracts.append(tracking)

    if BUYBACKPROGRAM_TRACK_PREFILL_CONTRACTS:
        # Get pending contracts that have no tracking assigned to them
        untracked_contracts = Contract.objects.filter(
            no_tracking=True, status="outstanding"
        )

        logger.debug("Got %s untracked contracts" % len(untracked_contracts))

        for contract in untracked_contracts:
            values["untracked_count"] += 1

            # Get notes for this contract
            contract.notes = ContractNotification.objects.filter(contract=contract)

            # Get the name for the issuer
            contract.issuer_name = EveEntity.objects.resolve_name(contract.issuer_id)

            # Get the name for the assignee
            contract.assignee_name = EveEntity.objects.resolve_name(
                contract.assignee_id
            )

    # Global view - fetch all programs with a linked wallet
    funded_programs = (
        Program.objects.filter(wallet__isnull=False)
        .select_related("wallet")
        .order_by("wallet__division_id", "name")
    )

    context = {
        "contracts": valid_contracts,
        "untracked_contracts": untracked_contracts,
        "values": values,
        "mine": True,
        "BUYBACKPROGRAM_TRACK_PREFILL_CONTRACTS": BUYBACKPROGRAM_TRACK_PREFILL_CONTRACTS,
        "funded_programs": funded_programs,
    }

    return render(request, "buybackprogram/stats.html", context)


@login_required
@permission_required("buybackprogram.basic_access")
def contract_details(request, contract_title):
    tracking = Tracking.objects.filter(tracking_number=contract_title).first()

    if tracking is None or tracking.contract is None:
        messages_plus.error(request, "Contract not found.")
        return redirect("buybackprogram:my_stats")

    if BUYBACKPROGRAM_RESTRICT_TRACKING_DETAILS:
        is_manager = request.user.has_perm(
            "buybackprogram.manage_programs"
        ) or request.user.has_perm("buybackprogram.manage_all_programs")

        is_issuer = (
            tracking.issuer_user is not None and tracking.issuer_user == request.user
        ) or CharacterOwnership.objects.filter(
            user=request.user,
            character__character_id=tracking.contract.issuer_id,
        ).exists()

        if not is_manager and not is_issuer:
            messages_plus.error(
                request,
                "You do not have permission to view this contract.",
            )
            return redirect("buybackprogram:my_stats")

    contract = tracking.contract

    # Get notes for this contract
    notes = ContractNotification.objects.filter(contract=contract)

    # Get items for this contract
    contract_items = ContractItem.objects.filter(contract=contract)

    # Get tracked items
    tracking_items = TrackingItem.objects.filter(tracking=tracking)

    # Find the difference in the created contract and original calculation
    for tracking_item in tracking_items:
        tracking_notes = []

        item_match = False
        quantity_match = False

        for contract_item in contract_items:
            if contract_item.eve_type == tracking_item.eve_type:
                item_match = True

                if contract_item.quantity == tracking_item.quantity:
                    quantity_match = True
                    break

        tracking_item.item_match = item_match

        if not item_match:
            tracking_notes.append(note_missing_from_contract(tracking_item.eve_type))

        if item_match and not quantity_match:
            tracking_notes.append(
                note_quantity_missing_from_contract(tracking_item.eve_type)
            )

        tracking_item.notes = tracking_notes

    for contract_item in contract_items:
        contract_notes = []

        item_match = False
        quantity_match = False

        for tracking_item in tracking_items:
            if contract_item.eve_type == tracking_item.eve_type:
                item_match = True

                if contract_item.quantity == tracking_item.quantity:
                    quantity_match = True
                    break

        contract_item.item_match = item_match

        if not item_match:
            contract_notes.append(note_missing_from_tracking(contract_item.eve_type))

        if item_match and not quantity_match:
            contract_notes.append(
                note_quantity_missing_from_tracking(contract_item.eve_type)
            )

        contract_item.notes = contract_notes

    # Get the name for the issuer
    contract.issuer_name = EveEntity.objects.resolve_name(contract.issuer_id)

    # Get the name for the assignee
    contract.assignee_name = EveEntity.objects.resolve_name(contract.assignee_id)

    # Sort lists by reverse quantity order
    contract_items = sorted(contract_items, key=lambda x: -x.quantity)
    tracking_items = sorted(tracking_items, key=lambda x: -x.quantity)

    context = {
        "notes": notes,
        "contract": contract,
        "contract_items": contract_items,
        "tracking": tracking,
        "tracking_items": tracking_items,
    }

    return render(request, "buybackprogram/contract_details.html", context)


@login_required
@permission_required("buybackprogram.basic_access")
def my_reverse_stats(request):
    values = {
        "outstanding": 0,
        "finished": 0,
        "outstanding_count": 0,
        "finished_count": 0,
    }

    characters = CharacterOwnership.objects.filter(user=request.user).values_list(
        "character__character_id", flat=True
    )

    # Get reverse trackings that have a linked contract for this user
    # The buyer is the contract issuer (they create the contract to the seller)
    tracking_numbers = (
        ReverseTracking.objects.filter(contract__isnull=False)
        .filter(contract__issuer_id__in=characters)
        .filter(contract__date_expired__gte=timezone.now())
        .prefetch_related("contract")
    )

    valid_contracts = []

    for tracking in tracking_numbers:
        tracking.contract.notes = ContractNotification.objects.filter(
            contract=tracking.contract
        )

        if tracking.contract.status == "outstanding":
            values["outstanding"] += tracking.contract.price
            values["outstanding_count"] += 1
        if tracking.contract.status == "finished":
            values["finished"] += tracking.contract.price
            values["finished_count"] += 1

        tracking.contract.issuer_name = EveEntity.objects.resolve_name(
            tracking.contract.issuer_id
        )
        tracking.contract.assignee_name = EveEntity.objects.resolve_name(
            tracking.contract.assignee_id
        )

        valid_contracts.append(tracking)

    # Buy requests this user submitted but never turned into a contract. The
    # stock stays reserved until the request is released or purged.
    pending_requests = list(
        ReverseTracking.objects.filter(issuer_user=request.user, contract__isnull=True)
        .select_related("program")
        .prefetch_related(
            Prefetch(
                "reversetrackingitem_set",
                queryset=ReverseTrackingItem.objects.select_related(
                    "eve_type"
                ).order_by("-quantity"),
                to_attr="items",
            )
        )
        .order_by("-created_at")
    )

    context = {
        "contracts": valid_contracts,
        "values": values,
        "pending_requests": pending_requests,
        "reservation_hours": BUYBACKPROGRAM_UNUSED_TRACKING_PURGE_LIMIT,
        "is_reverse_section": True,
    }

    return render(request, "buybackprogram/reverse_program/reverse_stats.html", context)


@login_required
@permission_required("buybackprogram.basic_access")
def reverse_contract_details(request, contract_title):
    tracking = ReverseTracking.objects.filter(tracking_number=contract_title).first()

    if tracking is None or tracking.contract is None:
        messages_plus.error(request, "Contract not found.")
        return redirect("buybackprogram:reverse_my_stats")

    if BUYBACKPROGRAM_RESTRICT_TRACKING_DETAILS:
        is_manager = request.user.has_perm(
            "buybackprogram.manage_programs"
        ) or request.user.has_perm("buybackprogram.manage_all_programs")

        is_issuer = (
            tracking.issuer_user is not None and tracking.issuer_user == request.user
        ) or CharacterOwnership.objects.filter(
            user=request.user,
            character__character_id=tracking.contract.issuer_id,
        ).exists()

        if not is_manager and not is_issuer:
            messages_plus.error(
                request,
                "You do not have permission to view this contract.",
            )
            return redirect("buybackprogram:reverse_my_stats")

    contract = tracking.contract

    # Notes for this contract
    notes = ContractNotification.objects.filter(contract=contract)

    # Items the player offered to receive (the actual contract items)
    contract_items = ContractItem.objects.filter(contract=contract)

    # Items the player originally requested (the reverse tracking items)
    tracking_items = ReverseTrackingItem.objects.filter(tracking=tracking)

    # Compare requested vs contract items and attach notes
    for tracking_item in tracking_items:
        tracking_notes = []
        item_match = False
        quantity_match = False

        for contract_item in contract_items:
            if contract_item.eve_type == tracking_item.eve_type:
                item_match = True
                if contract_item.quantity == tracking_item.quantity:
                    quantity_match = True
                    break

        tracking_item.item_match = item_match
        if not item_match:
            tracking_notes.append(note_missing_from_contract(tracking_item.eve_type))
        if item_match and not quantity_match:
            tracking_notes.append(
                note_quantity_missing_from_contract(tracking_item.eve_type)
            )
        tracking_item.notes = tracking_notes

    for contract_item in contract_items:
        contract_notes = []
        item_match = False
        quantity_match = False

        for tracking_item in tracking_items:
            if contract_item.eve_type == tracking_item.eve_type:
                item_match = True
                if contract_item.quantity == tracking_item.quantity:
                    quantity_match = True
                    break

        contract_item.item_match = item_match
        if not item_match:
            contract_notes.append(note_missing_from_tracking(contract_item.eve_type))
        if item_match and not quantity_match:
            contract_notes.append(
                note_quantity_missing_from_tracking(contract_item.eve_type)
            )
        contract_item.notes = contract_notes

    contract.issuer_name = EveEntity.objects.resolve_name(contract.issuer_id)
    contract.assignee_name = EveEntity.objects.resolve_name(contract.assignee_id)

    contract_items = sorted(contract_items, key=lambda x: -x.quantity)
    tracking_items = sorted(tracking_items, key=lambda x: -x.quantity)

    context = {
        "notes": notes,
        "contract": contract,
        "contract_items": contract_items,
        "tracking": tracking,
        "tracking_items": tracking_items,
        "is_reverse_section": True,
    }

    return render(
        request,
        "buybackprogram/reverse_program/reverse_contract_details.html",
        context,
    )


@login_required
@user_passes_test(can_manage_program_test)
def reverse_program_stats(request):
    """Reverse buyback stats for the program owner — contracts made TO their programs."""
    valid_contracts = []

    values = {
        "outstanding": 0,
        "finished": 0,
        "outstanding_count": 0,
        "finished_count": 0,
        "pending": 0,
        "pending_count": 0,
    }

    characters = CharacterOwnership.objects.filter(user=request.user).values_list(
        "character__character_id", flat=True
    )
    corporations = CharacterOwnership.objects.filter(user=request.user).values_list(
        "character__corporation_id", flat=True
    )

    # The program owner is the assignee — buyers create contracts TO them
    tracking_numbers = (
        ReverseTracking.objects.filter(contract__isnull=False)
        .filter(
            Q(contract__assignee_id__in=characters)
            | Q(contract__assignee_id__in=corporations)
        )
        .filter(contract__date_expired__gte=timezone.now())
        .prefetch_related("contract", "program")
    )

    for tracking in tracking_numbers:
        tracking.contract.notes = ContractNotification.objects.filter(
            contract=tracking.contract
        )

        if tracking.contract.status == "outstanding":
            values["outstanding"] += tracking.contract.price
            values["outstanding_count"] += 1
        if tracking.contract.status == "finished":
            values["finished"] += tracking.contract.price
            values["finished_count"] += 1

        tracking.contract.issuer_name = EveEntity.objects.resolve_name(
            tracking.contract.issuer_id
        )
        tracking.contract.assignee_name = EveEntity.objects.resolve_name(
            tracking.contract.assignee_id
        )

        valid_contracts.append(tracking)

    # Programs owned by this manager (for context)
    owned_programs = ReverseProgram.objects.filter(owner__user=request.user)

    # Buy requests without a linked ingame contract. These reserve stock in the
    # calculator until removed, so managers need to see and clean them up.
    pending_requests = ReverseTracking.objects.filter(contract__isnull=True)

    if not request.user.has_perm("buybackprogram.manage_all_programs"):
        pending_requests = pending_requests.filter(program__owner__user=request.user)

    pending_requests = list(
        pending_requests.select_related(
            "program", "issuer_user__profile__main_character"
        )
        .prefetch_related(
            Prefetch(
                "reversetrackingitem_set",
                queryset=ReverseTrackingItem.objects.select_related(
                    "eve_type"
                ).order_by("-quantity"),
                to_attr="items",
            )
        )
        .order_by("-created_at")
    )

    values["pending_count"] = len(pending_requests)
    values["pending"] = sum(pending.net_price for pending in pending_requests)

    context = {
        "contracts": valid_contracts,
        "values": values,
        "owned_programs": owned_programs,
        "pending_requests": pending_requests,
        "is_reverse_section": True,
    }

    return render(
        request,
        "buybackprogram/reverse_program/reverse_program_stats.html",
        context,
    )


@login_required
@user_passes_test(can_manage_program_test)
def reverse_tracking_remove(request, tracking_pk):
    tracking = ReverseTracking.objects.filter(pk=tracking_pk).first()

    if tracking is None:
        messages_plus.error(request, "Buy request not found.")
        return redirect("buybackprogram:reverse_program_stats")

    if tracking.contract is not None:
        messages_plus.error(
            request,
            "Only requests without a linked contract can be removed.",
        )
        return redirect("buybackprogram:reverse_program_stats")

    if tracking.program is not None:
        can_manage = tracking.program.user_can_manage(request.user)
    else:
        # Program was deleted, only global managers can clean these up
        can_manage = request.user.has_perm("buybackprogram.manage_all_programs")

    if not can_manage:
        messages_plus.error(
            request, "You do not have permission to remove this request."
        )
        return redirect("buybackprogram:reverse_program_stats")

    tracking.delete()

    messages_plus.warning(
        request,
        "Removed buy request %s and released its reserved stock."
        % tracking.tracking_number,
    )

    return redirect("buybackprogram:reverse_program_stats")


@login_required
@permission_required("buybackprogram.basic_access")
def reverse_tracking_release(request, tracking_pk):
    """Lets the issuer of a buy request release the stock it reserves when
    they no longer intend to create the contract."""
    tracking = ReverseTracking.objects.filter(
        pk=tracking_pk, issuer_user=request.user
    ).first()

    if tracking is None:
        messages_plus.error(request, "Buy request not found.")
        return redirect("buybackprogram:reverse_my_stats")

    if tracking.contract is not None:
        messages_plus.error(
            request,
            "This request already has a contract linked to it and can no longer be released.",
        )
        return redirect("buybackprogram:reverse_my_stats")

    program = tracking.program

    tracking.delete()

    messages_plus.success(
        request,
        "Buy request %s released. The reserved items are available to others again."
        % tracking.tracking_number,
    )

    if request.GET.get("from") == "stats":
        return redirect("buybackprogram:reverse_my_stats")

    if program is not None:
        return redirect(
            "buybackprogram:reverse_program_calculate", program_pk=program.pk
        )

    return redirect("buybackprogram:reverse_index")
