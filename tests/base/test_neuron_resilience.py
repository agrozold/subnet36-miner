import threading

from autoppia_web_agents_subnet.base.neuron import BaseNeuron, _is_benign_axon_scan_error


class DummyNeuron(BaseNeuron):
    async def forward(self, synapse):
        return synapse

    def run(self):
        raise NotImplementedError

    def resync_metagraph(self):
        raise NotImplementedError

    def set_weights(self):
        raise NotImplementedError


def test_sync_swallows_transient_registration_exception(monkeypatch):
    neuron = object.__new__(DummyNeuron)
    neuron._sync_lock = threading.RLock()
    neuron.check_registered = lambda: (_ for _ in ()).throw(TimeoutError("ssl handshake timed out"))
    neuron.should_sync_metagraph = lambda: False
    neuron.should_set_weights = lambda: False
    neuron.save_state = lambda: (_ for _ in ()).throw(AssertionError("save_state should not run on failed registration check"))

    sleep_calls = []
    monkeypatch.setattr("autoppia_web_agents_subnet.base.neuron.time.sleep", lambda seconds: sleep_calls.append(seconds))

    neuron.sync()

    assert sleep_calls == [5]


def test_benign_axon_scan_error_matches_common_scanner_paths():
    assert _is_benign_axon_scan_error(
        "UnknownSynapseError#123e4567-e89b-12d3-a456-426614174000: Synapse name 'favicon.ico' not found. Available synapses ['Synapse', 'StartRoundSynapse']"
    )
    assert _is_benign_axon_scan_error(
        "UnknownSynapseError#123e4567-e89b-12d3-a456-426614174000: Synapse name '' not found. Available synapses ['Synapse', 'StartRoundSynapse']"
    )
    assert not _is_benign_axon_scan_error(
        "UnknownSynapseError#123e4567-e89b-12d3-a456-426614174000: Synapse name 'StartAuctionSynapse' not found. Available synapses ['Synapse', 'StartRoundSynapse']"
    )
