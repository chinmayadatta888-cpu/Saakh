import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from app import card_urls, network
from app.network import Adapter
from scripts import network_check

WIFI = Adapter("192.168.1.7", "Wi-Fi", "Realtek WiFi 6 PCIe Adapter", gateway=True, metric=35, kind=71)
CABLE = Adapter("192.168.5.5", "Ethernet", "Realtek Gaming GbE Family Controller", metric=5)
TABLE = """
  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:8000           0.0.0.0:0              LISTENING       11
  TCP    127.0.0.1:18000        0.0.0.0:0              LISTENING       12
  TCP    192.168.1.7:8000       192.168.1.9:51000      ESTABLISHED     11
  TCP    [::1]:8000             [::]:0                 ABH\u00d6REN         13
"""


class AddressChoiceTests(unittest.TestCase):
    def test_the_adapter_with_the_default_route_wins(self):
        self.assertEqual(network.best([CABLE, WIFI]), WIFI)
        faster = Adapter("192.168.9.9", "Ethernet 2", gateway=True, metric=10)
        self.assertEqual(network.best([WIFI, faster, CABLE]), faster)
        self.assertEqual(network.best([CABLE]), CABLE)

    def test_virtual_adapters_are_skipped_even_with_the_default_route(self):
        for name, description, kind in (
                ("vEthernet (WSL (Hyper-V firewall))", "Hyper-V Virtual Ethernet Adapter", 6),
                ("VirtualBox Host-Only Network", "VirtualBox Host-Only Ethernet Adapter", 6),
                ("VMware Network Adapter VMnet8", "VMware Virtual Ethernet Adapter for VMnet8", 6),
                ("Ethernet 3", "TAP-Windows Adapter V9", 6), ("Work", "Cisco AnyConnect Secure Mobility Client", 6),
                ("ProtonVPN", "WireGuard Tunnel", 53), ("Tailscale", "Tailscale Tunnel", 53), ("Office", "", 23)):
            with self.subTest(name=name):
                other = Adapter("10.0.0.2", name, description, gateway=True, metric=1, kind=kind)
                self.assertEqual(network.best([other, WIFI]), WIFI)
                self.assertIsNone(network.best([other]))

    def test_addresses_that_a_phone_cannot_use_are_skipped(self):
        for address, up in (("169.254.3.4", True), ("127.0.0.1", True), ("8.8.4.4", True), ("192.168.1.8", False)):
            self.assertIsNone(network.best([Adapter(address, "Ethernet", up=up, gateway=True)]))
        with patch.object(network, "adapters", return_value=[]), self.assertRaises(RuntimeError):
            card_urls.lan_address()

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows_lists_its_adapters(self):
        found = {a.address: a for a in network.adapters()}
        self.assertTrue(found["127.0.0.1"].virtual)
        self.assertTrue(all(a.name for a in found.values()))


class StartupLogTests(unittest.TestCase):
    def announce(self, address):
        class Now:
            def __init__(self, target, daemon):
                self.start = target
        with patch.object(card_urls.threading, "Thread", Now), patch.object(card_urls, "reachable", return_value=True), \
                patch.object(card_urls, "address", return_value=address), self.assertLogs(card_urls.LOG) as logs:
            card_urls.announce()
        return logs

    def test_it_prints_the_address_in_the_qr_and_warns_when_a_phone_cannot_open_it(self):
        for local_only in (False, True):
            logs = self.announce(("http://192.168.1.7:8000", local_only))
            self.assertIn("http://192.168.1.7:8000/c/", logs.output[0])
            self.assertEqual("--host 0.0.0.0" in logs.output[1], local_only)
            self.assertEqual(logs.records[1].levelname, "WARNING" if local_only else "INFO")


class NetworkCheckTests(unittest.TestCase):
    def check(self, table=TABLE, answer=(True, "HTTP 200"), facts=None, base=""):
        out = io.StringIO()
        with patch.object(network_check, "run", return_value=table), patch.object(network_check, "answers", return_value=answer), \
                patch.object(network_check, "network_facts", return_value=facts or {}), \
                patch.object(network, "adapters", return_value=[CABLE, WIFI]), \
                patch.object(card_urls, "reachable", return_value=answer[0]), \
                patch.dict(os.environ, {"PUBLIC_BASE_URL": base}), redirect_stdout(out):
            ready = network_check.report(8000)
        return ready, out.getvalue()

    def test_bound_addresses_are_read_in_any_windows_language(self):
        self.assertEqual(network_check.bound_hosts(8000, TABLE), ["0.0.0.0", "::1"])
        self.assertEqual(network_check.bound_hosts(9000, TABLE), [])

    def test_a_good_setup(self):
        ready, text = self.check(facts={"category": "Private", "silent": 1, "answered": 4})
        self.assertTrue(ready)
        self.assertRegex(text, r"192\.168\.1\.7 +Wi-Fi +default route +USED FOR THE QR")
        self.assertIn("http://192.168.1.7:8000/c/", text)
        self.assertIn("-LocalPort 8000 -Action Allow -Profile Private", text)
        self.assertNotIn("WARNING", text)

    def test_a_server_for_this_computer_only(self):
        ready, text = self.check(TABLE.replace("0.0.0.0:8000 ", "127.0.0.1:8000 "), (False, "ConnectionRefusedError"))
        self.assertFalse(ready)
        self.assertIn("WARNING: not bound to 0.0.0.0", text)
        self.assertIn("NO   http://192.168.1.7:8000/health", text)

    def test_no_server(self):
        self.assertIn("not running", self.check("", (False, "ConnectionRefusedError"))[1])

    def test_a_wifi_that_keeps_devices_apart(self):
        ready, text = self.check(facts={"category": "Public", "silent": 22, "answered": 0})
        self.assertFalse(ready)
        self.assertIn("PROBABLY NOT", text)
        self.assertIn("hotspot", text)

    def test_public_base_url_is_used_as_is(self):
        text = self.check(base="https://cards.example.org")[1]
        self.assertIn("https://cards.example.org/c/", text)
        self.assertIn("From PUBLIC_BASE_URL", text)


if __name__ == "__main__":
    unittest.main()
