import threading

import numpy as np
import pytest

from senxor.core import Senxor
from senxor.error import SenxorNotConnectedError, SenxorReinitializationRequiredError
from senxor.interface.protocol import DeviceState
from tests.senxor.conftest import MockDevice, MockInterface


def _seed_mock_values(interface: MockInterface) -> None:
    interface.values[0xBA] = 0
    interface.values[0xB4] = 10
    interface.values[0xB1] = 0


class TrackingMockInterface(MockInterface):
    def __init__(self, device: MockDevice) -> None:
        super().__init__(device)
        self.bound_states: list[DeviceState] = []

    def bind_state(self, state: DeviceState) -> None:
        super().bind_state(state)
        self.bound_states.append(state)


class TestDeviceStateSync:
    @pytest.mark.parametrize(
        ("mode", "sensor_units", "dtype", "expected"),
        [("c", "dk", np.float32, 26.85), ("dk", "dk", np.uint16, 3000), ("adc", "adc", np.uint16, 3000)],
    )
    def test_frame_output_modes_and_acquisition(self, mode, sensor_units, dtype, expected, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        interface.values[0xB1] = 0x40
        senxor = Senxor(interface)
        status = senxor.set_frame_output(mode)
        assert status == {
            "mode": mode, "sensor_units": sensor_units, "frame_units": mode, "dtype": np.dtype(dtype).name,
        }
        assert interface.values[0xB1] & 0x40
        data = np.full(80 * 62, 3000, dtype=np.uint16).tobytes()
        monkeypatch.setattr(interface, "read", lambda _timeout=None: (None, data))
        senxor.start_stream()
        _, frame = senxor.read()
        assert frame.dtype == dtype
        assert frame[0, 0] == pytest.approx(expected)
        frames = []

        def capture(_header, image):
            frames.append(image)
            senxor._events._acquisition_stop.set()

        senxor._events._data_listener = capture
        senxor._events._acquisition_stop.clear()
        senxor._events._acquisition_loop()
        np.testing.assert_array_equal(frames[0], frame)
        senxor.stop_stream()

    def test_frame_output_rejects_streaming_and_unverified_sensor_encoding(self):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface)
        with pytest.raises(ValueError, match="Unsupported frame output"):
            senxor.set_frame_output("ck")
        senxor.start_stream()
        with pytest.raises(RuntimeError, match="Stop streaming"):
            senxor.set_frame_output("adc")
        senxor.stop_stream()
        interface.values[0x31] = 1
        with pytest.raises(RuntimeError, match="encoding"):
            senxor.set_frame_output("dk")

    def test_legacy_rounding_opt_in_applies_to_read_and_callbacks(self, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface)
        assert not senxor.get_celsius_rounding()
        senxor.set_celsius_rounding(True)
        data = np.full(80 * 62, 3000, dtype=np.uint16).tobytes()
        monkeypatch.setattr(interface, "read", lambda _timeout=None: (None, data))
        senxor.start_stream()
        with pytest.raises(RuntimeError, match="Stop capture"):
            senxor.set_celsius_rounding(False)
        _, frame = senxor.read()
        assert frame[0, 0] == pytest.approx(26.9)
        received = []

        def capture(_header, image):
            received.append(image)
            senxor._events._acquisition_stop.set()

        senxor._events._data_listener = capture
        senxor._events._acquisition_stop.clear()
        senxor._events._acquisition_loop()
        np.testing.assert_array_equal(received[0], frame)
        senxor.stop_stream()
        senxor.set_celsius_rounding(False)
        with pytest.raises(TypeError, match="boolean"):
            senxor.set_celsius_rounding(1)

    def test_frame_output_mismatch_requires_reinitialization(self, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface)
        original_write = interface.write_reg

        def ignore_adc(address, value):
            if address != 0xB1:
                original_write(address, value)

        monkeypatch.setattr(interface, "write_reg", ignore_adc)
        with pytest.raises(RuntimeError, match="ADC output readback"):
            senxor.set_frame_output("adc")
        with pytest.raises(SenxorReinitializationRequiredError):
            senxor.get_frame_output()

    def test_frame_output_final_readback_mismatch_requires_reinitialization(self, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface)
        monkeypatch.setattr(senxor, "get_frame_output", lambda: {
            "mode": "c", "sensor_units": "dk", "frame_units": "c", "dtype": "float32",
        })
        with pytest.raises(RuntimeError, match="changed during final readback"):
            senxor.set_frame_output("adc")
        with pytest.raises(SenxorReinitializationRequiredError):
            senxor.fields.ADC_ENABLE.read()

    def test_open_does_not_configure_device_if_stream_stop_fails(self, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        interface.values[0xB1] = 2
        writes = []
        original_write = interface.write_reg

        def ignore_stop(address, value):
            writes.append((address, value))
            if address != 0xB1:
                original_write(address, value)

        monkeypatch.setattr(interface, "write_reg", ignore_stop)
        with pytest.raises(RuntimeError, match="stream did not stop"):
            Senxor(interface)
        assert writes == [(0xB1, 0)]
        assert not interface.is_connected

    def test_concurrent_access_is_rejected_until_open_finishes(self, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface, auto_open=False)
        started = threading.Event()
        release = threading.Event()
        errors = []
        original_setup = senxor._setup_senxor

        def delayed_setup():
            started.set()
            assert release.wait(5)
            original_setup()

        def open_device():
            try:
                senxor.open()
            except Exception as error:
                errors.append(error)

        monkeypatch.setattr(senxor, "_setup_senxor", delayed_setup)
        thread = threading.Thread(target=open_device)
        thread.start()
        try:
            assert started.wait(5)
            with pytest.raises(SenxorReinitializationRequiredError, match="initialization"):
                senxor.fields.EMISSIVITY.get()
            with pytest.raises(SenxorReinitializationRequiredError, match="initialization"):
                senxor.open()
        finally:
            release.set()
            thread.join(5)
        assert not thread.is_alive()
        assert errors == []
        assert senxor.fields.EMISSIVITY.get() == 0

    def test_close_rejects_reopen_until_acquisition_thread_stops(self, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface)
        started = threading.Event()
        release = threading.Event()
        errors = []

        def delayed_read(_timeout=None):
            started.set()
            assert release.wait(5)
            return None, None

        monkeypatch.setattr(interface, "read", delayed_read)
        senxor._events._data_listener = lambda _header, _frame: None
        senxor._events._error_listener = errors.append
        senxor.start_stream()
        thread = senxor._events._acquisition_thread
        assert thread is not None
        assert started.wait(5)
        original_join = thread.join

        def skip_join(timeout=None):
            assert timeout == 3

        monkeypatch.setattr(thread, "join", skip_join)
        try:
            with pytest.raises(RuntimeError, match="Acquisition thread did not stop"):
                senxor.close()
            assert not interface.is_connected
            assert senxor._events._acquisition_thread is thread
            with pytest.raises(RuntimeError, match="Acquisition thread did not stop"):
                senxor.open()
        finally:
            release.set()
            original_join(5)
        assert not thread.is_alive()
        assert errors == []
        monkeypatch.setattr(thread, "join", original_join)
        senxor.open()
        assert senxor.is_connected
        senxor.close()

    def test_close_and_reopen_discards_cached_values(self):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        interface.values[0xCA] = 90
        senxor = Senxor(interface)
        assert senxor.fields.EMISSIVITY.get() == 90

        senxor.close()
        assert senxor.fields.cache["EMISSIVITY"] is None
        interface.values[0xCA] = 42
        senxor.open()

        assert senxor.fields.EMISSIVITY.get() == 42

    def test_disconnect_invalidates_cached_fields(self):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface)
        assert senxor.fields.EMISSIVITY.get() == 0
        interface.close()

        with pytest.raises(SenxorNotConnectedError):
            senxor.fields.EMISSIVITY.get()
        assert senxor.fields.cache["EMISSIVITY"] is None
        with pytest.raises(SenxorReinitializationRequiredError):
            senxor.fields.EMISSIVITY.get()

    @pytest.mark.parametrize("via_field", [False, True])
    def test_reset_invalidates_unrelated_cached_registers(self, via_field):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        interface.values[0xCA] = 90
        senxor = Senxor(interface)
        assert senxor.fields.EMISSIVITY.get() == 90
        if via_field:
            senxor.fields.SW_RESET.set(1)
        else:
            senxor.write_reg(0x00, 1)

        assert senxor.fields.cache["EMISSIVITY"] is None
        assert senxor.regs.cache[0xCA] is None
        interface.values[0xCA] = 42
        with pytest.raises(SenxorReinitializationRequiredError):
            senxor.fields.EMISSIVITY.get()
        senxor.close()
        senxor.open()
        assert senxor.fields.EMISSIVITY.get() == 42

    def test_reset_timeout_still_requires_reinitialization(self, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface)
        senxor.fields.EMISSIVITY.get()

        def fail_write(_address, _value):
            raise TimeoutError("reset acknowledgement lost")

        monkeypatch.setattr(interface, "write_reg", fail_write)
        with pytest.raises(TimeoutError):
            senxor.write_reg(0x00, 1)
        assert senxor.fields.cache["EMISSIVITY"] is None
        with pytest.raises(SenxorReinitializationRequiredError):
            senxor.fields.EMISSIVITY.get()

    def test_reset_during_empty_nonblocking_read_is_reported(self, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface)
        senxor.start_stream()

        def read_with_reset(_timeout=None):
            senxor.write_reg(0x00, 1)
            return None, None

        monkeypatch.setattr(interface, "read", read_with_reset)
        with pytest.raises(SenxorReinitializationRequiredError):
            senxor.read(block=False)

    @pytest.mark.parametrize("event", [False, True])
    def test_reset_during_acquisition_does_not_deliver_frame(self, event, monkeypatch):
        interface = TrackingMockInterface(MockDevice())
        _seed_mock_values(interface)
        senxor = Senxor(interface)
        senxor.start_stream()

        def read_with_reset(_timeout=None):
            senxor.write_reg(0x00, 1)
            return None, np.zeros(80 * 62, dtype=np.uint16).tobytes()

        monkeypatch.setattr(interface, "read", read_with_reset)
        if not event:
            with pytest.raises(SenxorReinitializationRequiredError):
                senxor.read()
        else:
            received = []
            errors = []
            senxor._events._data_listener = lambda _header, frame: received.append(frame)
            senxor._events._error_listener = errors.append
            senxor._events._acquisition_stop.clear()
            senxor._events._acquisition_loop()
            assert received == []
            assert len(errors) == 1
            assert isinstance(errors[0], SenxorReinitializationRequiredError)

    def test_open_syncs_state(self):
        interface = TrackingMockInterface(MockDevice())  # pyright: ignore[reportAbstractUsage]
        _seed_mock_values(interface)

        Senxor(interface, auto_open=True)
        assert len(interface.bound_states) >= 1
        state = interface.bound_states[-1]
        assert state.frame_shape == (62, 80)
        assert state.fps_divider == 10
        assert state.no_header is False
        assert state.is_streaming is False

    def test_field_write_syncs_state(self):
        interface = TrackingMockInterface(MockDevice())  # pyright: ignore[reportAbstractUsage]
        _seed_mock_values(interface)
        interface.values[0xB4] = 1

        senxor = Senxor(interface, auto_open=False)
        senxor.open()

        before = len(interface.bound_states)
        senxor.write_reg(senxor.regs.FRAME_MODE.address, 0b00100000)
        assert len(interface.bound_states) == before + 1
        assert interface.bound_states[-1].no_header is True

    def test_bind_state_on_default_mock(self, mock_interface: MockInterface):
        _seed_mock_values(mock_interface)
        senxor = Senxor(mock_interface, auto_open=False)
        senxor.open()
        senxor.write_reg(senxor.regs.EMISSIVITY.address, 95)
        assert mock_interface._device_state is not None

    def test_user_callback_after_state_sync(self):
        interface = TrackingMockInterface(MockDevice())  # pyright: ignore[reportAbstractUsage]
        _seed_mock_values(interface)

        senxor = Senxor(interface, auto_open=False)
        senxor.open()

        order: list[str] = []

        def on_changed(_updated: dict[str, int]) -> None:
            order.append("user")
            assert interface._device_state is not None
            assert interface._device_state.no_header is True

        senxor.on_fields_changed(on_changed)
        senxor.write_reg(senxor.regs.FRAME_MODE.address, 0b00100000)
        assert order == ["user"]
