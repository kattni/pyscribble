import sys
from types import SimpleNamespace
from uuid import UUID

import pytest

if sys.platform != "darwin":
    pytest.skip("CoreBluetooth exists only on Apple platforms", allow_module_level=True)

from pyscribble.ble.corebluetooth import _translate, _uuid_from_cb  # noqa: E402
from pyscribble.ble.transport import BluetoothError, PairingFailed  # noqa: E402


def test_short_cbuuids_expand_to_the_bluetooth_base():
    assert _uuid_from_cb(SimpleNamespace(UUIDString="FEBB")) == UUID(
        "0000febb-0000-1000-8000-00805f9b34fb"
    )
    assert _uuid_from_cb(
        SimpleNamespace(UUIDString="ADAF0200-4669-6C65-5472-616E73666572")
    ) == UUID("adaf0200-4669-6c65-5472-616e73666572")


@pytest.mark.parametrize(
    "domain,code",
    [
        ("CBATTErrorDomain", 5),
        ("CBATTErrorDomain", 8),
        ("CBATTErrorDomain", 15),
        ("CBErrorDomain", 14),
    ],
)
def test_authentication_errors_become_pairing_failed(domain, code):
    error = SimpleNamespace(
        domain=domain, code=code, localizedDescription="Authentication is insufficient."
    )
    assert isinstance(_translate(error), PairingFailed)


def test_other_errors_stay_generic():
    error = SimpleNamespace(
        domain="CBErrorDomain", code=7, localizedDescription="The connection timed out."
    )
    translated = _translate(error)
    assert type(translated) is BluetoothError
    assert "timed out" in str(translated)
