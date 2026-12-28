"""Offline tests for automatic local IBKR Gateway installation."""

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from invest.brokers import ibkr_gateway_setup
from invest.brokers.ibkr_gateway_setup import GatewaySetupError, ensure_gateway_installed, install_gateway


def _archive(path: Path, *, extra_entries=None):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("bin/run.sh", "#!/bin/sh\necho ok\n")
        archive.writestr("root/conf.yaml", 'sslCert: "vertx.jks"\nsslPwd: "mywebapi"\n')
        archive.writestr("dist/gateway.jar", b"jar")
        for name, data in extra_entries or []:
            archive.writestr(name, data)


class GatewaySetupTests(unittest.TestCase):
    """Synthetic archives only; no network or certificate commands run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _fake_provision(self, directory: Path, ca_bundle: Path):
        (directory / "root" / "vertx.jks").write_bytes(b"synthetic-keystore")
        ca_bundle.write_text("-----BEGIN CERTIFICATE-----\nsynthetic\n-----END CERTIFICATE-----\n", encoding="utf-8")

    def test_install_downloads_extracts_and_provisions(self):
        target = self.root / "managed" / "clientportal.gw"
        with (
            patch.object(ibkr_gateway_setup, "_download_archive", side_effect=lambda destination, url=None: _archive(destination)),
            patch.object(ibkr_gateway_setup, "_provision_certificate", side_effect=self._fake_provision),
        ):
            ca_bundle = install_gateway(target)
        self.assertTrue((target / "bin" / "run.sh").is_file())
        self.assertTrue((target / "root" / "conf.yaml").is_file())
        self.assertTrue((target / "root" / "vertx.jks").is_file())
        self.assertTrue((target / ibkr_gateway_setup.MARKER_NAME).is_file())
        self.assertTrue(ca_bundle.is_file())
        self.assertEqual(ca_bundle, self.root / "managed" / ".clientportal.gw.invest-ca.crt")
        self.assertTrue((target / "bin" / "run.sh").stat().st_mode & 0o100)

    def test_install_rejects_unsafe_archive_path(self):
        target = self.root / "clientportal.gw"
        with (
            patch.object(ibkr_gateway_setup, "_download_archive", side_effect=lambda destination, url=None: _archive(destination, extra_entries=[("../escape.txt", "bad")])),
            patch.object(ibkr_gateway_setup, "_provision_certificate", side_effect=self._fake_provision),
        ):
            with self.assertRaises(GatewaySetupError):
                install_gateway(target)
        self.assertFalse((self.root / "escape.txt").exists())
        self.assertFalse(target.exists())

    def test_install_rejects_nonempty_directory(self):
        target = self.root / "clientportal.gw"
        target.mkdir()
        (target / "keep.txt").write_text("user data", encoding="utf-8")
        with self.assertRaises(GatewaySetupError):
            install_gateway(target)
        self.assertTrue((target / "keep.txt").is_file())

    def test_ensure_uses_managed_marker_without_redownload(self):
        directory = self.root / "clientportal.gw"
        (directory / "bin").mkdir(parents=True)
        (directory / "root").mkdir()
        (directory / "bin" / "run.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (directory / "root" / "conf.yaml").write_text("sslPwd: mywebapi\n", encoding="utf-8")
        (directory / ibkr_gateway_setup.MARKER_NAME).write_text("{}\n", encoding="utf-8")
        managed_ca = ibkr_gateway_setup.gateway_ca_bundle_path(directory)
        managed_ca.write_text("managed", encoding="utf-8")
        with patch.object(ibkr_gateway_setup, "install_gateway") as installer:
            resolved, ca = ensure_gateway_installed({"gateway_dir": str(directory), "gateway_ca_bundle": "/stale/old-ca.crt"})
        self.assertEqual(resolved, directory)
        self.assertEqual(ca, str(managed_ca))
        installer.assert_not_called()

    def test_ensure_existing_layout_without_marker_provisions_certificate(self):
        directory = self.root / "clientportal.gw"
        (directory / "bin").mkdir(parents=True)
        (directory / "root").mkdir()
        (directory / "bin" / "run.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (directory / "root" / "conf.yaml").write_text('sslCert: "vertx.jks"\nsslPwd: "mywebapi"\n', encoding="utf-8")
        with patch.object(ibkr_gateway_setup, "_provision_certificate", side_effect=self._fake_provision) as provision:
            resolved, ca = ensure_gateway_installed({"gateway_dir": str(directory)})
        self.assertEqual(resolved, directory)
        provision.assert_called_once()
        self.assertTrue(Path(ca).is_file())
        self.assertTrue((directory / ibkr_gateway_setup.MARKER_NAME).is_file())

    def test_configured_ca_bundle_is_not_overwritten(self):
        directory = self.root / "clientportal.gw"
        (directory / "bin").mkdir(parents=True)
        (directory / "root").mkdir()
        (directory / "bin" / "run.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (directory / "root" / "conf.yaml").write_text('sslPwd: "mywebapi"\n', encoding="utf-8")
        with patch.object(ibkr_gateway_setup, "_provision_certificate") as provision:
            resolved, ca = ensure_gateway_installed({"gateway_dir": str(directory), "gateway_ca_bundle": "/custom/ca.crt"})
        self.assertEqual(resolved, directory)
        self.assertEqual(ca, "/custom/ca.crt")
        provision.assert_not_called()


if __name__ == "__main__":
    unittest.main()
