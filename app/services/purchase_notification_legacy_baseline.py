"""Zatwierdzony baseline faktur sprzed śledzenia payloadów. Bez danych kontrahentów."""
from __future__ import annotations

from datetime import UTC, datetime

LEGACY_BASELINE_REASON = "LEGACY_PRE_NOTIFICATION_TRACKING"
LEGACY_BASELINE_SOURCE_TASK_ID = "GWO-IFG-PURCHASE-NOTIFICATION-SWEEP-IMPLEMENTATION-2026-12-11"
LEGACY_BASELINE_CHECKSUM = "cbd6b0aa855e52a8ec651eb418d0fa4a8c43d56559aa998049fb4effbc54af21"


def legacy_baseline_metadata() -> dict[str, int | str]:
    """Checksum zbioru. Bez numerów KSeF, kwot i kontrahentów."""
    return {
        "set_count": len(LEGACY_BASELINE_INVOICE_IDS),
        "set_checksum": LEGACY_BASELINE_CHECKSUM,
    }


def seed_legacy_baseline(session) -> int:
    """Wstawia brakujące wiersze. Powtórzenie nie zmienia zbioru."""
    from uuid import UUID

    from app.persistence.models.purchase_notification_baseline import (
        PurchaseNotificationBaselineORM,
    )

    inserted = 0
    metadata = legacy_baseline_metadata()
    for raw_id in LEGACY_BASELINE_INVOICE_IDS:
        invoice_id = UUID(raw_id)
        existing = session.get(PurchaseNotificationBaselineORM, invoice_id)
        if existing is not None:
            continue
        session.add(
            PurchaseNotificationBaselineORM(
                invoice_id=invoice_id,
                reason=LEGACY_BASELINE_REASON,
                source_task_id=LEGACY_BASELINE_SOURCE_TASK_ID,
                metadata_json=metadata,
                created_at=datetime.now(UTC),
            )
        )
        inserted += 1
    session.flush()
    return inserted


LEGACY_BASELINE_INVOICE_IDS: tuple[str, ...] = (
    "00142db5-5b28-4180-9424-610425a4ee5b",
    "0021580c-2830-4be4-be32-e123b2d10850",
    "05639f72-0412-4d7a-8b32-8e0a06f7bc14",
    "059f1a1c-2f2a-4a69-8d1c-82ccc116fce9",
    "0c26905b-216e-445a-8a2e-2fdd8b984063",
    "0d1d04f4-6f7c-44c5-8a2a-b4ad52539b31",
    "0da5200f-eb58-4902-a410-becd4251157a",
    "1dd6c331-01c9-4f97-810e-1cc1a442b0e7",
    "24342d0c-3ed4-49ac-a032-4b96aa19ba75",
    "24953751-89e5-4497-ad65-6b00964156ed",
    "27e24f4f-a26c-4e88-acff-07f3648e0a3b",
    "2cbae9aa-4dea-4c92-8f4b-97f254e186aa",
    "396c75dc-1b10-47b2-9e45-7c1f19e5221f",
    "3bf2f1aa-3133-412c-833d-32f87ad28693",
    "3e7c179d-b8d3-4fb2-a647-e82865b0a411",
    "3ed116f8-48f8-4e51-950f-70ad1b39d463",
    "3f9617d2-a722-4a17-a84b-dad9e6e110eb",
    "475d0501-a264-4a1c-bba3-e2726432d490",
    "4779aa8f-6990-4b2e-96d9-309931aa9956",
    "49be4b33-6c0c-4c4e-b33d-c00dba260ad4",
    "4d40a502-2615-4caf-858b-55fe2e14925b",
    "508f9d61-7b89-4b1f-b826-dfde3cd8be9f",
    "526f2eee-2d8e-429f-a09e-7fec63d6acef",
    "52e5cb6c-378f-4606-82cb-88bc06be47e0",
    "5f6e9694-0b3e-48bb-89bc-a6cddf5b123b",
    "5f84ed98-6617-4cfe-a0ed-7e8135c9867c",
    "62fe8f2e-58cc-471d-ad80-816f7275b3e7",
    "642105d0-360c-4d23-9383-216d4aaebe6a",
    "6c03cb95-0d5a-4a76-95f6-bf3b9bd6f635",
    "6ce943f8-7acd-402d-a4e1-1faf58d3803d",
    "6e026438-ed9f-4742-9fc9-25bde571988a",
    "6e7ae8a7-88c9-4093-b8b7-506007a6fc72",
    "74d76e31-dc6e-4c37-a53d-28021ffd74e5",
    "7d77042e-3797-4ae2-89c5-49c78f9e83a8",
    "83422f7b-123c-4102-be5b-24e476a33c56",
    "843204f5-8362-4871-80ce-2206a7835966",
    "874d551e-d803-461e-91fd-2410d009a373",
    "88ad17ad-a607-478e-b6d3-6a2efb61cca7",
    "89e4c7b5-97ed-4664-ba7f-85d466b31807",
    "8caa1eba-7b5a-44ab-89ad-2174b080d052",
    "8fd5de90-03ca-4f19-b4cc-2bfca31c6fd6",
    "90382418-2cfb-469d-8a08-98206c2bb31d",
    "90b5d737-7ece-4c2d-9dc0-e47f6387c519",
    "90b95c81-097b-431a-8e1c-adb0cac9aec4",
    "90d0ed52-b559-4f46-a0fd-cbb36896b2ca",
    "9ff0b819-fbfe-4719-9aac-797601ab1c90",
    "a24660c9-7069-423c-ba6f-8327f008d24e",
    "a35dc6ca-d463-4a4a-a91e-9210aa462103",
    "a55b03f3-8d57-47db-822a-d01239155ad7",
    "a57d8550-ff21-4bcf-ab6e-e37713429ab0",
    "a643eca2-9187-451f-900b-da3958c25e56",
    "afa0bf99-f7f4-4665-82d4-7477943ae85b",
    "b15d584c-cae8-450d-b7fb-4e29b4d1a3cd",
    "b60d55ff-eeb5-4ad8-9d8b-d93a3ba7ce1d",
    "b6110614-20ce-43ce-9c6d-ca09cfe707d7",
    "b740d0ed-7ff2-4f65-8b05-4c359ffa8f60",
    "bb26aa7c-7ffe-411b-901c-ec134fa4b200",
    "bccd066d-fda8-4f97-981f-da377c14f32f",
    "be9306d2-efd1-47a6-98c4-3976bbc70d47",
    "becca3c2-a657-4a9b-b70c-9fc305e71bb5",
    "c00abf9e-141d-43f0-a049-dfd68ce40889",
    "c7fa2650-f98f-4be7-952a-7a63c3d6c0b5",
    "caa4030f-325d-4887-b74e-9e4d0bec51e7",
    "cad2dc5e-1e93-4c40-8171-f3e9f01699ff",
    "cdc96f27-9d3c-4d34-837f-a8cffbff7917",
    "d8d1679b-8422-4104-9761-7742dfc6c6df",
    "da01ddff-713d-416e-8768-3b9e2aa39d43",
    "dfabf78a-c185-4fc8-9f0e-e12dc2fffd87",
    "dff66d60-8ad3-4429-93f6-068bbc54c405",
    "e457f60a-1aab-4de5-9987-93cc01e9c3d9",
    "e55e62fc-f349-4d84-90b5-2e27526540a5",
    "e9bbced9-971a-452d-8c8a-74cdc01b3352",
    "ea80e897-3d9a-464b-8ad3-7a3bcce8b664",
    "ec454400-53cc-4467-ae0f-aec8207a5d35",
    "ed485ecc-a364-4f67-91c3-1f2dffb877ea",
    "f2c3a781-4623-4f5d-9a70-6a19d0c73f13",
    "f58def14-15d8-4e03-b2fb-19b9b59d598e",
    "f610f400-859e-4e62-b433-46839a506539",
    "fa331dda-e0b3-4671-8fc5-7b3b3b8736a9",
    "feba26bd-7a27-4139-b08b-d2bf0c80690b",
)

