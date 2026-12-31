"""Offline provisioning tests. Panel writes and lost responses are simulated in memory."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "files"))
import bot_users as B
import xui_users as X


class Inventory:
    def __init__(self):
        reality = {"settings": {"publicKey": "example"}, "serverNames": ["example.invalid"], "shortIds": ["00"]}
        self.rows = {
            iid: {"id": iid, "tag": tag, "port": port, "protocol": "vless", "enable": True,
                  "settings": {"clients": []}, "streamSettings": {"network": net, "security": "reality",
                                                                  "realitySettings": reality}}
            for iid, tag, port, net in [(1, "tcp", 8443, "tcp"), (2, "http", 11139, "xhttp"),
                                       (3, "relay", 1111, "xhttp")]
        }
        self.calls = []
        self.lose_response = None
        self.reject_write = None
        self.lose_followup = False
        self.offline_reads = 0
        self.partial_add = False
        self.partial_update = False

    def __call__(self, path, body=None):
        if path == "/inbounds/list":
            if self.offline_reads:
                self.offline_reads -= 1
                raise TimeoutError
            return deepcopy(list(self.rows.values()))
        self.calls.append((path, deepcopy(body)))
        if self.reject_write and path.startswith(self.reject_write):
            raise RuntimeError("Test panel refused write")
        result = None
        if path == "/inbounds/add":
            iid = max(self.rows) + 1
            self.rows[iid] = {"id": iid, **body}
            result = deepcopy(self.rows[iid])
        elif path.startswith("/inbounds/update/"):
            iid = int(path.rsplit("/", 1)[1])
            self.rows[iid].update(body)
        elif path == "/clients/add":
            for iid in body["inboundIds"][:1] if self.partial_add else body["inboundIds"]:
                clients = self.rows[iid]["settings"]["clients"]
                client = deepcopy(body["client"])
                if iid != 1:
                    client.pop("flow", None)
                clients.append(client)
        elif path.startswith("/clients/update/"):
            rows = [self.rows[1]] if self.partial_update else list(self.rows.values())
            for row in rows:
                for client in X.js(row["settings"])["clients"]:
                    if client["email"] == path.rsplit("/", 1)[1]:
                        update = dict(body)
                        if row["id"] != 1:
                            update.pop("flow", None)
                        client.update(update)
        else:
            raise AssertionError(f"Unexpected panel call: {path}")
        if self.lose_response == path:
            self.lose_response = None
            self.offline_reads = int(self.lose_followup)
            raise TimeoutError
        return result


def panel(key="s1", accepting=True, direct=False):
    cls = X.DirectPanel if direct else X.Panel
    p = cls(key, key, "https://panel.invalid", "dummy", "endpoint.invalid", 20000, 20010,
            vless_tags=["tcp"] if direct else ["tcp", "http"],
            sub_url="" if direct else "http://vpn.invalid/sub/", accepting=accepting)
    p._call = Inventory()
    return p


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        self.s1 = panel()
        self.s2 = panel("s2")
        self.s3 = panel("s3", direct=True)
        self.messages = []
        self.files = []
        self.panels = {p.key: p for p in (self.s1, self.s2, self.s3)}
        access = Mock()
        access.name.return_value = "Operator"
        self.access = access
        self.ui = self.screen()
        keys = patch.object(X, "wg_keys", return_value=("local-private", "local-public"))
        public = patch.object(X, "wg_pub", return_value="local-public")
        qr = patch.object(X, "qr_png", return_value=b"png")
        for mock in (keys, public, qr):
            mock.start()
            self.addCleanup(mock.stop)

    def screen(self, owner=False):
        return B.UsersUI(lambda _, **m: self.messages.append(m), lambda *a, **kw: self.files.append(a),
                         "100" if owner else "200", self.panels, role="owner" if owner else "operator",
                         owner="100", access=self.access)

    def test_transfer_profiles(self):
        self.access.operators = {"200": {"name": "Operator"}}
        owner = self.screen(True)
        for p in (self.s1, self.s3):
            uid = p.create_direct("Anna") if p.direct_only else p.create_user("Anna")[0]["id"]
            card = f"u:{p.key}:{uid}"
            before = deepcopy(p._call.rows)
            for target in ("200", "owner"):
                owner.on_callback(card)
                owner.on_callback(self.button("assign:"))
                owner.on_callback(self.button("pick:"))
                confirm = self.button("give:")
                self.ui.on_callback(confirm)
                writes = len(p._call.calls)
                owner.on_callback(confirm)
                owner.on_callback(confirm)
                self.assertEqual(len(p._call.calls), writes + 1)
                self.assertEqual(bool(self.ui.users(p.key)), target == "200")
            self.assertEqual(p._call.rows, before)

    def test_move_existing_operator_with_linked_vless(self):
        self.access.operators = {"200": {}, "300": {}}
        owner = self.screen(True)
        new = self.screen()
        new.chat = "300"
        uid = self.legacy_s2_user(vless=True)["id"]
        before = deepcopy(self.s2._call.rows)
        before[uid]["remark"] = "Anna #op300"
        self.s2._call.lose_response = f"/inbounds/update/{uid}"
        owner.on_callback(f"assign:s2:{uid}")
        options = json.loads(self.messages[-1]["reply_markup"])["inline_keyboard"]
        owner.on_callback(next(b["callback_data"] for row in options for b in row if "300" in b["text"]))
        owner.on_callback(self.button("give:"))
        self.assertEqual(self.s2._call.rows, before)
        self.assertEqual(new.user("s2", uid)["op"], "300")
        with self.assertRaises(RuntimeError):
            self.ui.on_callback(f"dis:s2:{uid}")
        self.assertTrue(new.user("s2", uid)["enable"])

    def test_transfer_stale(self):
        self.access.operators = {"200": {"name": "Operator"}}
        owner = self.screen(True)
        uid = self.s3.create_direct("Anna")
        for failure in ("revoke", "change", "cancel", "expired"):
            self.access.is_operator.return_value = True
            owner.on_callback(f"assign:s3:{uid}")
            owner.on_callback(self.button("pick:"))
            confirm = self.button("give:")
            self.access.is_operator.return_value = failure != "revoke"
            if failure == "change":
                self.s3.set_enable(uid, False)
            if failure == "expired":
                with patch.object(B.time, "monotonic", return_value=float("inf")):
                    owner.on_callback(confirm)
                self.assertIsNone(owner.user("s3", uid)["op"])
            if failure == "cancel":
                owner.on_callback("users")
            writes = len(self.s3._call.calls)
            owner.on_callback(confirm)
            self.assertEqual(len(self.s3._call.calls), writes)

    def legacy_s2_user(self, vless=False):
        legacy = panel()
        legacy._call = self.s2._call
        ib, _ = legacy.create_user("Anna", remark="Anna #op200")
        if vless:
            legacy.create_vless(ib["id"], "Anna")
        return ib

    def button(self, prefix):
        markup = json.loads(self.messages[-1]["reply_markup"])
        return next(b["callback_data"] for row in markup["inline_keyboard"] for b in row
                    if b["callback_data"].startswith(prefix))

    def start(self, name):
        self.ui.on_callback("new")
        self.ui.on_text(name)

    def test_stale_server_button_cannot_consume_new_request(self):
        self.start("Anna")
        old = self.button("srv:s1")
        self.start("Beth")
        current = self.button("srv:s1")
        self.ui.on_callback(old)
        self.assertFalse(self.s1.wg_users())
        self.ui.on_callback(current)
        self.ui.on_callback(current)
        self.assertEqual([u["remark"] for u in self.s1.wg_users()], ["Beth #op200"])

    def test_existing_only_provision_guards_apply_at_panel(self):
        inbound = self.legacy_s2_user()
        self.assertFalse(self.s2.accepting)
        self.s2._call.calls.clear()
        for op in (lambda: self.s2.create_user("Another"), lambda: self.s2.add_device(inbound["id"], "Phone"),
                   lambda: self.s2.create_vless(inbound["id"], "Existing")):
            with self.assertRaises(RuntimeError):
                op()
        self.assertFalse(self.s2._call.calls)

    def test_lost_wg_response_recovers_one_profile(self):
        self.start("Anna")
        choice = self.button("srv:s1")
        self.s1._call.lose_response = "/inbounds/add"
        self.ui.on_callback(choice)
        self.ui.on_callback(choice)
        user, = self.s1.wg_users()
        self.assertEqual(user["remark"], "Anna #op200")
        self.assertEqual(len(self.files), 2)

    def test_unverified_wireguard_retry_finds_original_account(self):
        self.start("Anna")
        choice = self.button("srv:s1")
        other = self.button("srv:s3")
        self.s1._call.lose_response = "/inbounds/add"
        self.s1._call.lose_followup = True
        self.ui.on_callback(choice)
        self.assertEqual(self.button("srv:"), choice)
        self.ui.on_callback(other)
        self.ui.on_callback(choice)
        self.assertEqual(len(self.files), 2)
        self.assertFalse(self.s3.direct_users())
        self.assertEqual([path for path, _ in self.s1._call.calls], ["/inbounds/add"])

    def test_lost_direct_response_recovers_one_direct_client(self):
        self.start("Anna")
        choice = self.button("srv:s3")
        self.s3._call.lose_response = "/clients/add"
        self.ui.on_callback(choice)
        self.ui.on_callback(choice)
        user, = self.s3.direct_users()
        self.assertEqual(user["remark"], "Anna #op200")
        self.assertEqual(len(self.files), 1)
        self.assertFalse(self.s3._call.rows[3]["settings"]["clients"])

    def test_stale_device_prompt_and_server_choice_respect_retirement(self):
        ib = self.legacy_s2_user()
        self.start("Beth")
        current = self.button("srv:s1").split(":")[-1]
        self.s2._call.calls.clear()
        self.ui.on_callback(f"srv:s2:{current}")
        self.s2.accepting = True
        self.ui.on_callback(f"dev:s2:{ib['id']}")
        self.s2.accepting = False
        self.ui.on_text("Tablet")
        self.ui.on_callback(f"vl:s2:{ib['id']}")
        self.ui.on_callback(f"send:s2:{ib['id']}")
        self.assertFalse(self.s2._call.calls)
        self.assertEqual(len(self.files), 2)

    def test_device_after_unverified_write_is_found_even_when_replayed(self):
        ib, _ = self.s1.create_user("Anna", remark="Anna #op200")
        self.ui.on_callback(f"dev:s1:{ib['id']}")
        self.s1._call.lose_response = f"/inbounds/update/{ib['id']}"
        self.s1._call.lose_followup = True
        self.ui.on_text("Tablet")
        retry = self.button("devretry:")
        self.ui.on_callback(retry)
        self.ui.on_callback(retry)
        user, = self.s1.wg_users()
        self.assertEqual(len(user["devices"]), 2)
        self.assertEqual(len(self.files), 2)
        self.assertEqual(len(self.s1._call.calls), 2)

    def test_delivery_failure_leaves_profile_available_to_resend(self):
        self.start("Anna")
        choice = self.button("srv:s1")
        with patch.object(self.ui, "send_file", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.ui.on_callback(choice)
        self.ui.on_callback(choice)
        user, = self.s1.wg_users()
        self.ui.on_callback(f"send:s1:{user['id']}")
        self.assertEqual(len(self.files), 2)
        self.assertEqual(len(self.s1._call.calls), 1)

    def test_subscription_replay_keeps_the_last_delivered_link(self):
        ib = self.legacy_s2_user(vless=True)
        original = self.s2.wg_users()[0]["vless"]
        self.ui.on_callback(f"vl:s2:{ib['id']}")
        old_button = self.button("vsnew:")
        self.ui.on_callback(old_button)
        new_link = self.s2.sub_link(ib["id"])
        self.assertNotEqual(new_link, self.s2.sub_url + original["client"]["subId"])
        self.ui.on_callback(old_button)
        self.assertEqual(self.s2.sub_link(ib["id"]), new_link)
        self.assertEqual(original["client"]["id"], self.s2.wg_users()[0]["vless"]["client"]["id"])

    def test_retry_partial_subscription_reuses_the_pending_replacement(self):
        ib, _ = self.s1.create_user("Anna", remark="Anna #op200")
        self.s1.create_vless(ib["id"], "Anna")
        tcp, = self.s1._call.rows[1]["settings"]["clients"]
        xhttp, = self.s1._call.rows[2]["settings"]["clients"]
        old = tcp["subId"]
        self.ui.on_callback(f"vl:s1:{ib['id']}")
        callback = self.button("vsnew:")
        self.s1._call.partial_update = True
        self.ui.on_callback(callback)
        new = tcp["subId"]
        self.assertNotEqual(new, old)
        self.assertEqual(xhttp["subId"], old)
        self.assertEqual(self.button("vsnew:"), callback)
        self.s1._call.partial_update = False
        self.ui.on_callback(callback)
        self.assertEqual(tcp["subId"], new)
        self.assertEqual(xhttp["subId"], new)
        self.assertEqual(tcp["id"], xhttp["id"])

    def test_restart_can_reconcile_partially_rotated_subscription(self):
        ib, _ = self.s1.create_user("Anna", remark="Anna #op200")
        self.s1.create_vless(ib["id"], "Anna")
        tcp, = self.s1._call.rows[1]["settings"]["clients"]
        xhttp, = self.s1._call.rows[2]["settings"]["clients"]
        self.ui.on_callback(f"vl:s1:{ib['id']}")
        old_button = self.button("vsnew:")
        self.s1._call.partial_update = True
        self.ui.on_callback(old_button)
        old_ids = {tcp["subId"], xhttp["subId"]}
        self.assertEqual(len(old_ids), 2)
        self.s1._call.partial_update = False
        self.ui = self.screen()
        self.ui.on_callback(old_button)
        self.ui.on_callback(f"vl:s1:{ib['id']}")
        self.assertIn("разные ссылки подписки", self.messages[-1]["text"])
        self.ui.on_callback(self.button("vsnew:"))
        self.assertEqual(tcp["subId"], xhttp["subId"])
        self.assertNotIn(tcp["subId"], old_ids)
        self.assertIn(self.s1.sub_link(ib["id"]), self.messages[-1]["text"])

    def test_stale_subscription_snapshot_refuses_unrelated_assignment(self):
        ib, _ = self.s1.create_user("Anna", remark="Anna #op200")
        self.s1.create_vless(ib["id"], "Anna")
        self.ui.on_callback(f"vl:s1:{ib['id']}")
        callback = self.button("vsnew:")
        self.s1._call.rows[2]["settings"]["clients"][0]["subId"] = "independently-changed"
        self.s1._call.calls.clear()
        self.ui.on_callback(callback)
        self.assertFalse(self.s1._call.calls)
        self.assertEqual(self.button("vl:"), f"vl:s1:{ib['id']}")

    def test_failed_wireguard_restore_keeps_linked_vless_disabled(self):
        ib, _ = self.s1.create_user("Anna", remark="Anna #op200")
        self.s1.create_vless(ib["id"], "Anna")
        self.s1.set_enable(ib["id"], False, remark="[del] Anna #op200")
        self.s1._call.reject_write = "/inbounds/update/"
        self.ui = self.screen(owner=True)
        self.ui.on_callback(f"restore:s1:{ib['id']}")
        user, = self.s1.wg_users()
        self.assertFalse(user["enable"])
        self.assertTrue(user["remark"].startswith("[del] "))
        self.assertTrue(all(not c["enable"] for c in user["vless"]["copies"]))
        self.assertEqual(self.button("restore:"), f"restore:s1:{ib['id']}")

    def test_failed_vless_restore_surfaces_mismatch_and_retries(self):
        ib, _ = self.s1.create_user("Anna", remark="Anna #op200")
        self.s1.create_vless(ib["id"], "Anna")
        self.s1.set_enable(ib["id"], False, remark="[del] Anna #op200")
        self.s1._call.reject_write = "/clients/update/"
        self.ui = self.screen(owner=True)
        self.ui.on_callback(f"restore:s1:{ib['id']}")
        retry = self.button("restore:")
        self.ui.on_callback(self.button("u:"))
        self.assertIn("WireGuard: включён. VLESS: отключён.", self.messages[-1]["text"])
        self.assertEqual(self.button("ena:"), f"ena:s1:{ib['id']}")
        self.assertEqual(self.button("dis:"), f"dis:s1:{ib['id']}")
        self.s1._call.reject_write = None
        self.ui.on_callback(retry)
        user, = self.s1.wg_users()
        self.assertTrue(user["enable"])
        self.assertTrue(all(c["enable"] for c in user["vless"]["copies"]))

    def test_failed_wireguard_disable_surfaces_mismatch_and_retries(self):
        ib, _ = self.s1.create_user("Anna", remark="Anna #op200")
        self.s1.create_vless(ib["id"], "Anna")
        self.s1._call.reject_write = "/inbounds/update/"
        self.ui.on_callback(f"dis:s1:{ib['id']}")
        self.ui.on_callback(self.button("u:"))
        self.assertIn("WireGuard: включён. VLESS: отключён.", self.messages[-1]["text"])
        self.s1._call.reject_write = None
        self.ui.on_callback(self.button("dis:"))
        user, = self.s1.wg_users()
        self.assertFalse(user["enable"])
        self.assertTrue(all(not c["enable"] for c in user["vless"]["copies"]))

    def test_partial_vless_disable_still_disables_wireguard(self):
        ib, _ = self.s1.create_user("Anna", remark="Anna #op200")
        self.s1.create_vless(ib["id"], "Anna")
        self.s1._call.partial_update = True
        self.ui.on_callback(f"markyes:s1:{ib['id']}")
        self.ui.on_callback(self.button("u:"))
        self.assertIn("WireGuard: отключён. VLESS: включён частично.", self.messages[-1]["text"])
        self.s1._call.partial_update = False
        self.ui.on_callback(f"markyes:s1:{ib['id']}")
        user, = self.s1.wg_users()
        self.assertTrue(user["remark"].startswith("[del] "))
        self.assertFalse(user["enable"])
        self.assertTrue(all(not c["enable"] for c in user["vless"]["copies"]))

    def test_orphaned_vless_link_reserves_wireguard_port(self):
        self.s1.port_hi = self.s1.port_lo + 1
        orphan = {"email": "old", "id": "old", "comment": f"wg:inbound-{self.s1.port_lo}"}
        self.s1._call.rows[1]["settings"]["clients"].append(orphan)
        ib, _ = self.s1.create_user("Beth")
        self.assertEqual(ib["port"], self.s1.port_hi)
        self.assertIsNone(self.s1.wg_users()[0]["vless"])

    def test_direct_live_tag_on_relay_port_is_refused(self):
        self.s3._call.rows[1]["port"] = 1111
        with self.assertRaises(RuntimeError):
            self.s3.create_direct("Beth")
        with self.assertRaises(RuntimeError):
            self.s3.direct_users()
        self.assertFalse(self.s3._call.calls)

    def test_global_client_mutation_rejects_a_relay_collision(self):
        ib, _ = self.s1.create_user("Anna")
        client = self.s1.create_vless(ib["id"], "Anna")["client"]
        self.s1._call.rows[3]["settings"]["clients"].append({**client, "comment": "relay"})
        self.s1._call.calls.clear()
        with self.assertRaises(RuntimeError):
            self.s1.new_sub(ib["id"])
        with self.assertRaises(RuntimeError):
            self.s1.set_enable(ib["id"], False)
        with self.assertRaises(RuntimeError):
            self.s1.delete_user(ib["id"])
        self.assertFalse(self.s1._call.calls)

    def test_partial_vless_attachment_preserves_existing_identity(self):
        ib, _ = self.s1.create_user("Anna", remark="Anna #op200")
        self.s1._call.partial_add = True
        with self.assertRaises(RuntimeError):
            self.s1.create_vless(ib["id"], "Anna")
        original, = self.s1._call.rows[1]["settings"]["clients"]
        self.s1._call.partial_add = False
        self.ui.on_callback(f"vl:s1:{ib['id']}")
        retry, = self.s1._call.rows[2]["settings"]["clients"]
        self.assertEqual((original["id"], original["subId"]), (retry["id"], retry["subId"]))
        self.assertFalse(self.s1._call.rows[3]["settings"]["clients"])


if __name__ == "__main__":
    unittest.main()
