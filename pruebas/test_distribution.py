if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cliente import first_run

# El lanzador (Tkinter) solo corre en Windows; en Linux (CI y la imagen de Docker) no se importa.
solo_windows_tk = unittest.skipUnless(sys.platform == "win32", "lanzador con Tkinter: solo en Windows")

class DistributionTests(unittest.TestCase):
    def test_empty_installation_is_rejected_without_writing(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): first_run.validate_game(d)
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_unknown_executable_is_rejected_without_modification(self):
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/"LoveRitmo.exe";exe.write_bytes(b"unsupported")
            with self.assertRaises(ValueError): first_run.validate_game(d)
            self.assertEqual(exe.read_bytes(), b"unsupported")

    def test_clean_checkout_requires_setup_before_launcher_import(self):
        with tempfile.TemporaryDirectory() as d, patch.object(first_run,"BASE",Path(d)):
            self.assertFalse(first_run.ready())

class DisplayTests(unittest.TestCase):
    @solo_windows_tk
    def test_every_resolution_has_a_launcher_entry_and_a_valid_shape(self):
        from cliente.display_adapter import SIZES, WIDE
        from cliente.launcher_app import RESOLUTIONS
        self.assertEqual(set(RESOLUTIONS.values()), set(SIZES))
        for key in WIDE:
            width, height = SIZES[key]
            self.assertTrue(width * 3 > height * 4 and width * 5 <= height * 12, key)

    def test_screen_and_monitor_modes_limit_the_choices(self):
        from cliente.display_adapter import fits_screen
        modes = {(1920, 1080), (1600, 900), (1280, 720)}
        self.assertTrue(fits_screen("900p", (1920, 1080), modes))
        self.assertFalse(fits_screen("1440p", (1920, 1080), modes))       # mayor que la pantalla
        self.assertFalse(fits_screen("1050p-16x10", (1920, 1080), modes))  # el monitor no tiene ese modo

    def test_settings_keep_fps_when_only_the_resolution_changes(self):
        from cliente.display_adapter import save_settings, load_settings
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(load_settings(d), {"resolution": "original", "fps": "libre"})
            save_settings(d, "900p", "vsync")
            save_settings(d, "1080p")
            self.assertEqual(load_settings(d), {"resolution": "1080p", "fps": "vsync"})
            with self.assertRaises(ValueError):
                save_settings(d, "900p", "turbo")


def fixed_bot_settings(value):
    """Bots de prueba que no leen data/shop-items.json (lo genera el juego y no esta en git)."""
    profiles = [{"name": f"Bot{i}", "form": "Form_00_Female", "level": 10 * i, "accuracy": 100,
                 "appearance": [0] * 5} for i in range(1, 6)]
    return {"count": int(value.get("count", 0)), "profiles": profiles}


class RealtimeOpcodeConsoleTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("servidor.juego.bots.validate_settings", fixed_bot_settings)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_format_event_includes_direction_hex_and_name(self):
        from herramientas.live_console import format_event
        recv_line, recv_style = format_event({"time": 1700000000, "event": "received", "identifier": 25, "name": "CS_CREATE_ROOM", "payload_bytes": 33})
        sent_line, sent_style = format_event({"time": 1700000000, "event": "sent", "identifier": 26, "name": "SC_CREATE_ROOM", "payload_bytes": 3, "body_hex": "010100"})
        unimpl_line, unimpl_style = format_event({"time": 1700000000, "event": "unimplemented", "identifier": 294, "name": "packet_294", "payload_bytes": 2, "body_hex": "0200", "subcommand": 2})
        self.assertEqual(recv_style, "recv")
        self.assertIn("<- [CS]", recv_line)
        self.assertIn("25 (0x0019) CS_CREATE_ROOM (33 B)", recv_line)
        self.assertEqual(sent_style, "sent")
        self.assertIn("-> [SC]", sent_line)
        self.assertIn("26 (0x001A) SC_CREATE_ROOM (3 B)  010100", sent_line)
        self.assertEqual(unimpl_style, "warn")
        self.assertIn("!! [CS]", unimpl_line)
        self.assertIn("294 (0x0126)", unimpl_line)
        self.assertIn("SIN RESPUESTA", unimpl_line)
        # Sin el subcomando en la linea no se sabe que pidio el cliente de los paquetes que llevan varias
        # peticiones dentro (272 = parejas, 294 = misiones).
        self.assertIn("(subcomando 2)", unimpl_line)

    def test_opcode_console_logger_writes_realtime_to_console_without_file(self):
        from herramientas.live_console import OpcodeConsoleLogger
        lines = []
        with tempfile.TemporaryDirectory() as d:
            logger = OpcodeConsoleLogger(color=False, echo=lines.append)
            self.assertIsNone(logger.log_path)
            logger.banner(Path(d) / "runtime-server.ndjson")
            logger.log_event({"time": 1700000001, "event": "received", "identifier": 901, "name": "CS_KEEPALIVE", "payload_bytes": 0}, show_noise=False)
            self.assertFalse(any("901" in line for line in lines))
            logger.log_event({"time": 1700000002, "event": "received", "identifier": 901, "name": "CS_KEEPALIVE", "payload_bytes": 0}, show_noise=True)
            self.assertTrue(any("901 (0x0385)" in line for line in lines))
            logger.log_event({"time": 1700000003, "event": "unimplemented", "identifier": 555, "name": "packet_555", "payload_bytes": 4, "body_hex": "01020304"})
            self.assertTrue(any("555 (0x022B) packet_555" in line for line in lines))
            logger.log_event({"time": 1700000004, "event": "unimplemented", "identifier": 272, "name": "CS_SEND_NEWCOUPLE", "payload_bytes": 1, "subcommand": 4})
            summary = "\n".join(logger.summary_lines())
            self.assertIn("paquetes recibidos: 1, enviados: 0", summary)
            self.assertIn("555 packet_555", summary)
            self.assertIn("272 CS_SEND_NEWCOUPLE: 1 vez(es), 1 B [subcomandos: 4]", summary)
            logger.close()
            self.assertEqual(list(Path(d).iterdir()), [])

    @solo_windows_tk
    def test_incremental_tail_skip_to_end_only_reads_new_events(self):
        from cliente.launcher_app import IncrementalTail
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "runtime-server.ndjson"
            path.write_text('{"event": "received", "identifier": 1}\n', encoding="utf-8")
            tail = IncrementalTail()
            tail.skip_to_end(path)
            self.assertEqual(tail.read(path), [])
            with path.open("a", encoding="utf-8") as stream:
                stream.write('{"event": "sent", "identifier": 2}\n')
            self.assertEqual(tail.read(path), ['{"event": "sent", "identifier": 2}'])

    def test_shop_economy_opcodes_registered_in_contracts_and_protocol(self):
        import json
        from servidor.comun import protocol
        contracts = json.loads((Path(__file__).resolve().parents[1] / "servidor" / "packet_contracts.json").read_text(encoding="utf-8"))
        by_id = {entry["id"]: entry for entry in contracts["packets"]}
        expected = {
            0x0088: "SC_SEND_ECONOMIC",
            0x00B6: "CS_REQ_ECONOMIC",
            0x00D3: "CS_USER_EVENT_SHOP_BUY",
            0x00D4: "SC_USER_EVENT_SHOP_BUY",
            0x00DD: "CS_WORD_EVENT_SHOP_INFO",
            0x00DE: "SC_WORD_EVENT_SHOP_INFO",
            0x00DF: "CS_WORD_EVENT_SHOP_APP",
            0x00E0: "SC_WORD_EVENT_SHOP_APP",
            0x030F: "SC_ANS_CASHEVENT",
            0x080F: "CS_REQ_PRODUCE_PROCESS",
            0x0810: "SC_ANS_PRODUCE_PROCESS",
            0x085F: "CS_REQ_SALESYSTEM",
            0x0860: "SC_ANS_SALESYSTEM",
        }
        for opcode, name in expected.items():
            self.assertEqual(getattr(protocol, name), opcode)
            self.assertIn(opcode, by_id)
            self.assertEqual(by_id[opcode]["name"], name)
            self.assertEqual(by_id[opcode]["transform_selector"], 1)

    def test_extended_opcodes_registered_in_contracts_and_protocol(self):
        import json
        from servidor.comun import protocol
        contracts = json.loads((Path(__file__).resolve().parents[1] / "servidor" / "packet_contracts.json").read_text(encoding="utf-8"))
        by_id = {entry["id"]: entry for entry in contracts["packets"]}
        self.assertEqual(protocol.CS_LOGIN, 0x0001)
        self.assertEqual(by_id[1]["name"], "CS_LOGIN")
        plain = {0x0258: "NULL_PACKET", 0x02BF: "SA_NOTIFY"}
        rc4 = {
            0x0807: "CS_REQ_CHAMPIONSHIP", 0x0808: "SC_ANS_CHAMPIONSHIP",
            0x080B: "CS_REQ_TREASUREHUNT", 0x080C: "SC_ANS_TREASUREHUNT",
            0x080D: "CS_REQ_GAMEMODE_INFO", 0x080E: "SC_ANS_GAMEMODE_INFO",
            0x0825: "CS_REQ_CAPTURE_BATTLE", 0x0826: "SC_ANS_CAPTURE_BATTLE",
            0x0827: "CS_REQ_COUPLESHOPPING", 0x0828: "SC_ANS_COUPLESHOPPING",
            0x0829: "CS_REQ_CURRENT_CAPTURE_INFO", 0x082A: "SC_ANS_CURRENT_CAPTURE_INFO",
            0x082F: "CS_REQ_CHALLENGE", 0x0830: "SC_ANS_CHALLENGE",
            0x0831: "CS_REQ_FIGURE_SKATING", 0x0832: "SC_ANS_FIGURE_SKATING",
            0x0833: "CS_REQ_LIMITEDITEM", 0x0834: "SC_ANS_LIMITEDITEM",
            0x0835: "CS_REQ_STASH", 0x0836: "SC_ANS_STASH",
            0x0837: "CS_REQ_TRADE", 0x0838: "SC_ANS_TRADE",
            0x0839: "CS_REQ_GAMEAI", 0x083A: "SC_ANS_GAMEAI",
            0x0845: "CS_REQ_PUZZLE_BOOK", 0x0846: "SC_ANS_PUZZLE_BOOK",
            0x0847: "CS_REQ_AMAZING_DUO", 0x0848: "SC_ANS_AMAZING_DUO",
            0x084B: "CS_REQ_ITEM_COLOR_DYE", 0x084C: "SC_ANS_ITEM_COLOR_DYE",
            0x0853: "CS_REQ_YEARCOLLECTION", 0x0854: "SC_ANS_YEARCOLLECTION",
            0x0859: "CS_REQ_RESERVEDITEM", 0x085A: "SC_ANS_RESERVEDITEM",
            0x0861: "CS_REQ_SERVERTIME", 0x0862: "SC_ANS_SERVERTIME",
            0x0879: "CS_REQ_ACTIONITEM", 0x087A: "SC_ANS_ACTIONITEM",
        }
        for opcode, name in plain.items():
            self.assertEqual(getattr(protocol, name), opcode)
            self.assertEqual(by_id[opcode]["name"], name)
            self.assertEqual(by_id[opcode]["transform_selector"], 4294967295)
        for opcode, name in rc4.items():
            self.assertEqual(getattr(protocol, name), opcode)
            self.assertEqual(by_id[opcode]["name"], name)
            self.assertEqual(by_id[opcode]["transform_selector"], 1)

    def test_mode_20_event_scoring_rounds_and_bots(self):
        import json, struct
        from types import SimpleNamespace
        from servidor.juego.room_runtime import RoomSession

        with tempfile.TemporaryDirectory() as d:
            songs_path = Path(d) / "songs.json"
            songs_path.write_text(json.dumps([{"ID": 2124, "BPM": 120, "Second": 180, "StartDelayTime": 0}]), encoding="utf-8")
            catalog = SimpleNamespace(entries={"0:2124": {}})
            session = RoomSession(catalog, mode=20, songs_path=songs_path, bot_count=1)
            session.start()

            # Captura real de 18 B en modo 20 subcomando 1 (judge=4 WOW)
            pkt_wow = bytes.fromhex("140001245b00000000f9001d00042fba0043")
            # Baile >= 0 (fin del compas 29): el bot contesta con ese mismo compas, antes que el humano.
            replies = session.mode_score(pkt_wow, slot=0)
            self.assertEqual(len(replies), 2)
            bot_id, bot_body = replies[0]
            self.assertEqual((bot_id, len(bot_body)), (187, 19))
            self.assertEqual(struct.unpack("<HBBIHhHBf", bot_body)[2], 1)
            self.assertEqual(struct.unpack("<HBBIHhHBf", bot_body)[6], 29)
            resp_id, resp_body = replies[-1]
            self.assertEqual(resp_id, 187)
            self.assertEqual(len(resp_body), 19)
            mode, sub, slot, total, res16, h1, h2, judge, moment = struct.unpack("<HBBIHhHBf", resp_body)
            self.assertEqual((mode, sub, slot, total, judge), (20, 1, 0, 23332, 4))
            self.assertEqual(session.score, 23332)

            # Subcomando 2 (consulta de ronda tras WOW) -> exito (1)
            r2 = session.mode_score(struct.pack("<HBB", 20, 2, 1), slot=0)
            self.assertEqual(r2, [(187, struct.pack("<HBBB", 20, 2, 1, 1))])

            # Subcomando 3 (observado: 140003) -> 4 B limpios
            r3 = session.mode_score(bytes.fromhex("140003"), slot=0)
            self.assertEqual(r3, [(187, struct.pack("<HBB", 20, 3, 0))])

            # En el modo 20 los bots solo contestan al compas del humano: sin reloj propio.
            session.bot_clock = 0.0
            self.assertEqual(session.tick_bots(now=30.0), [])

    def test_bomb_meeting_nonstop_and_team_modes(self):
        import json, struct
        from types import SimpleNamespace
        from servidor.juego.room_runtime import RoomSession

        with tempfile.TemporaryDirectory() as d:
            songs_path = Path(d) / "songs.json"
            songs_path.write_text(json.dumps([{"ID": 2124, "BPM": 120, "Second": 180, "StartDelayTime": 0}]), encoding="utf-8")
            catalog = SimpleNamespace(entries={"0:2124": {}})

            # Modo Bomba (4): 153 (15B) -> 154 (16B) y 151 (7B)
            bomb = RoomSession(catalog, mode=4, songs_path=songs_path, bot_count=0)
            bomb.start()
            bomb_judge = struct.pack("<IHHHBf", 1200, 1, 2, 1, 4, 1.5)     # la nota va desde 1 (0x0087e158)
            pkts = bomb.handle(153, bomb_judge, slot=0)
            self.assertEqual(pkts[0][0], 154)
            self.assertEqual((len(pkts[0][1]), pkts[0][1][0], struct.unpack_from("<I", pkts[0][1], 1)[0]), (16, 0, 1200))
            self.assertEqual([(p, len(b)) for p, b in pkts[1:]], [(151, 7)])

            # Modo Cita (5): 163 (17B) -> 164 (22B)
            meet = RoomSession(catalog, mode=5, songs_path=songs_path, bot_count=0)
            meet.add_human(1, 2, b"Chica", 1, 1)
            meet.start()
            mjudge = struct.pack("<IHHHBfBB", 500, 1, 0, 0, 4, 2.0, 2, 0xff)
            [(pid, mresp)] = meet.handle(163, mjudge, slot=0)
            self.assertEqual((pid, len(mresp), mresp[0], mresp[16], mresp[17]), (164, 22, 0, 2, 0xff))
            self.assertEqual(struct.unpack_from("<I", mresp, 1)[0], 500)

            # Modos Nonstop (17, 18): 186 sub 1 (16B -> 20B) y sub 2 (5B -> 6B)
            nonstop = RoomSession(catalog, mode=17, songs_path=songs_path, bot_count=0)
            nonstop.start()
            n1 = struct.pack("<HBIHHfB", 17, 1, 900, 0, 0, 1.0, 1)
            [(pid, nr1)] = nonstop.handle(186, n1, slot=0)
            self.assertEqual((pid, len(nr1), nr1[3], struct.unpack_from("<I", nr1, 4)[0]), (187, 20, 0, 900))
            [(pid, nr2)] = nonstop.handle(186, struct.pack("<HBH", 17, 2, 10), slot=0)
            self.assertEqual((pid, len(nr2), nr2[3]), (187, 6, 0))

            # Modo Batalla grupal (2): captura real 134 (17B) -> 135 (29B) alineado
            team = RoomSession(catalog, mode=2, songs_path=songs_path, bot_count=1)
            team.assign_teams()
            team.start()
            pkt_134 = bytes.fromhex("71330000000014120001000459c2973f00")
            [(pid, resp135)] = team.handle(134, pkt_134, slot=0)
            self.assertEqual((pid, len(resp135)), (135, 29))
            self.assertEqual(resp135[0], 0)
            self.assertEqual(struct.unpack_from("<I", resp135, 1)[0], 0x3371)
            self.assertEqual(struct.unpack_from("<HHBf", resp135, 7), (18, 1, 4, struct.unpack_from("<f", pkt_134, 12)[0]))

    def test_five_requested_modes_fixes(self):
        import json, struct
        from types import SimpleNamespace
        from unittest import mock
        from servidor.juego import room_runtime

        with tempfile.TemporaryDirectory() as d:
            songs_path = Path(d) / "songs.json"
            songs_path.write_text(json.dumps([{"ID": 2124, "BPM": 120, "Second": 180, "StartDelayTime": 0}]), encoding="utf-8")
            catalog = SimpleNamespace(entries={"0:2124": {}})

            # 1) Mucho Beat (13): sub 1 incluye bots, BeatTime se activa y tick_bots emite 187 de 22 B
            bpp = room_runtime.RoomSession(catalog, mode=13, songs_path=songs_path, bot_count=2)
            bpp.start()
            [(pid, s1)] = bpp.handle(186, bytes.fromhex("0d0001"), slot=0)
            self.assertEqual((pid, s1), (187, struct.pack("<HBB", 13, 1, 3)))
            pkt_13 = bytes.fromhex("0d000280100000000029000000040000403f0000")
            beat_times = []
            with mock.patch.object(room_runtime, "BPP_BEAT_WOWS", 2):
                for _ in range(3):
                    [(pid, r)] = bpp.handle(186, pkt_13, slot=0)
                    self.assertEqual((pid, len(r)), (187, 22))
                    beat_times.append(r[19])
            self.assertEqual(beat_times, [0, 1, 1])
            bpp.bot_clock = 0.0
            bpp_bots = bpp.tick_bots(now=4.5)
            self.assertTrue(bpp_bots)
            self.assertTrue(all(p == 187 and len(b) == 22 and b[2] == 2 for p, b in bpp_bots))

            # 2) Batalla Grupal (2 / 7): combo humano en 135 y bots con note_id=1 (sin leer [-1])
            grp = room_runtime.RoomSession(catalog, mode=7, songs_path=songs_path, bot_count=2)
            grp.assign_teams()
            grp.start()
            pkt_134 = bytes.fromhex("71330000000014120001000459c2973f00")
            [(pid, g135)] = grp.handle(134, pkt_134, slot=0)
            red_c, blue_c = struct.unpack_from("<HH", g135, 24)
            self.assertEqual((pid, red_c + blue_c), (135, 0x14))
            grp.bot_clock = 0.0
            grp_bots = grp.tick_bots(now=4.5)
            self.assertTrue(grp_bots)
            self.assertTrue(all(p == 135 and len(b) == 29 and struct.unpack_from("<H", b, 9)[0] == 1 for p, b in grp_bots))

            # 3) Wow Holic (29): 186 de 20 B -> 187 de 21 B y bots activos con 21 B
            wow = room_runtime.RoomSession(catalog, mode=29, songs_path=songs_path, bot_count=2)
            wow.start()
            pkt_29 = bytes.fromhex("1d00010000403f26120000010000002800000004")
            [(pid, w187)] = wow.handle(186, pkt_29, slot=0)
            self.assertEqual((pid, len(w187), w187[3]), (187, 21, 0))
            wow.bot_clock = 0.0
            wow_bots = wow.tick_bots(now=4.5)
            self.assertTrue(wow_bots)
            self.assertTrue(all(p == 187 and len(b) == 21 and b[:3] == b"\x1d\x00\x01" for p, b in wow_bots))

            # 4) Batalla de puntaje (12): permite jugar solo con bots y tick_bots cierra duelos con sub 3
            ace_solo = room_runtime.RoomSession(catalog, mode=12, songs_path=songs_path, bot_count=0)
            self.assertEqual(ace_solo.start(), [(43, b"\x02")])
            ace = room_runtime.RoomSession(catalog, mode=12, songs_path=songs_path, bot_count=3)
            ace.assign_teams()
            start_pkts = ace.start()
            self.assertEqual(start_pkts[0], (43, b"\x01"))
            self.assertTrue(all(ace.team_lists()))
            [(pid, a_s1)] = ace.handle(186, struct.pack("<HB", 12, 1), slot=0)
            self.assertEqual((pid, a_s1[:3]), (187, struct.pack("<HB", 12, 1)))
            ace.bot_clock = 0.0
            with mock.patch.object(room_runtime, "DUEL_NOTES", 2):
                ace_bots = ace.tick_bots(now=8.5)
            self.assertTrue(any(p == 187 and b[2] == 2 and len(b) == 17 for p, b in ace_bots))
            self.assertTrue(any(p == 187 and b[2] == 3 and len(b) == 12 for p, b in ace_bots))

            # 5) Titulo arriba (14): acepta 186 sub 2 de 20 B (1 punto por barra de 3 WOW), sub 4 (0e0004), voto a bots y tick_bots
            title = room_runtime.RoomSession(catalog, mode=14, songs_path=songs_path, bot_count=2)
            title.start()
            pkt_14 = bytes.fromhex("0e0002e93100000000db001a000400c0c6428080")
            [(pid, t2)] = title.handle(186, pkt_14, slot=0)
            self.assertEqual((pid, len(t2), t2[19], struct.unpack_from("<H", t2, 20)[0]), (187, 22, 0, 0))
            title.handle(186, pkt_14, slot=0)
            [(pid, t2_full)] = title.handle(186, pkt_14, slot=0)
            self.assertEqual((pid, len(t2_full), t2_full[19], struct.unpack_from("<H", t2_full, 20)[0]), (187, 22, 1, 1))
            [(pid, t3)] = title.handle(186, struct.pack("<HBB", 14, 3, 1), slot=0)
            self.assertEqual((pid, t3), (187, struct.pack("<HBB", 14, 3, 1)))
            [(pid, t4)] = title.handle(186, bytes.fromhex("0e0004"), slot=0)
            self.assertEqual((pid, t4), (187, struct.pack("<HBB", 14, 4, 1)))
            title.bot_clock = 0.0
            t_bots = title.tick_bots(now=4.5)
            self.assertTrue(t_bots)
            self.assertTrue(all(p == 187 and len(b) == 22 and b[:3] == b"\x0e\x00\x02" for p, b in t_bots))
            title.finish()
            self.assertEqual(title.result_extras, [])

    def test_mucho_beat_hora_beat_and_rewards(self):
        import json, struct
        from types import SimpleNamespace
        from unittest import mock
        from servidor.juego import room_runtime
        from servidor.juego.rewards import song_rewards

        with tempfile.TemporaryDirectory() as d:
            songs_path = Path(d) / "songs.json"
            songs_path.write_text(json.dumps([{"ID": 2124, "BPM": 120, "Second": 180, "StartDelayTime": 0}]), encoding="utf-8")
            catalog = SimpleNamespace(entries={"0:2124": {}})
            session = room_runtime.RoomSession(catalog, mode=13, songs_path=songs_path, bot_count=1)
            session.start()
            # Un Beat por evento para seguir la cuenta (el valor real sale al azar de beat_reward).
            session.beat_reward, session.beat_good = (1, 1), (0, 0)

            def send_phrase(judge, client_beat=0, slot=0):
                pkt = bytearray(bytes.fromhex("0d000280100000000029000000040000403f0000"))
                pkt[13] = judge
                struct.pack_into("<H", pkt, 18, client_beat)
                [(pid, resp)] = session.handle(186, bytes(pkt), slot=slot)
                self.assertEqual((pid, len(resp)), (187, 22))
                return resp[19], struct.unpack_from("<H", resp, 20)[0]

            # El tercer WOW activa Hora Beat de inmediato; desde ahi cada WOW suma Beat en el HUD incluso jugando solo
            self.assertEqual(send_phrase(4), (0, 0))
            self.assertEqual(send_phrase(4), (0, 0))
            self.assertEqual(send_phrase(4), (1, 0))
            self.assertEqual(send_phrase(4), (1, 1))
            self.assertEqual(send_phrase(255), (1, 1))  # progreso/heartbeat no rompe ni suma

            # Un juicio del bot en tick_bots (slot!=0) no debe romper la Hora Beat del jugador humano
            session.bot_clock = 0.0
            with mock.patch.object(session.rng, "choices", return_value=[3]):
                bot_pkts = session.tick_bots(now=4.5)
            self.assertTrue(bot_pkts)
            self.assertEqual(send_phrase(4, slot=0), (1, 2))

            # Cualquier juicio distinto de WOW (Bien=3) corta Hora Beat al instante y exige otros 3 WOW
            self.assertEqual(send_phrase(3), (0, 2))
            self.assertEqual(send_phrase(4), (0, 2))
            self.assertEqual(send_phrase(4), (0, 2))
            self.assertEqual(send_phrase(4), (1, 2))
            self.assertEqual(send_phrase(4), (1, 3))

            # Al terminar la partida (>=30s), el paquete 81 y self.rewards[0] suman los Beat juntados en la cancion
            session.started_at -= 45.0
            res = session.finish()
            base_exp, base_beat = song_rewards(session.scores[0], 1, 1, judges=session.judge_tally.get(0))
            self.assertEqual(session.rewards[0], (base_exp, base_beat + 3))
            self.assertEqual(struct.unpack_from("<hh", res, 27 + 5), session.rewards[0])

    def test_battle_tournament_18b_packets_and_bots(self):
        import json, struct
        from servidor.juego import room_runtime
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            songs_path = Path(d) / "songs.json"
            songs_path.write_text(json.dumps([{"ID": 2124, "BPM": 120, "StartDelayTime": 0, "Second": 120}]), encoding="utf-8")
            catalog = mock.Mock(entries={"0:2124": {}})
            tour = room_runtime.RoomSession(catalog, mode=27, songs_path=songs_path, bot_count=2)
            tour.start()
            # Paquete real de LoveRitmo.exe: 18 bytes (0x12, dos bytes de relleno al final).
            pkt_18 = bytes.fromhex("1b00010019000032010200042fbae83f0000")
            # Los dos bots contestan la misma nota (73) y el 187 la cierra con un solo juicio del rival.
            *bot_notes, (pid, body) = tour.handle(186, pkt_18, slot=0)
            self.assertEqual([(p, len(b)) for p, b in bot_notes], [(73, 19)] * 2)
            self.assertEqual((pid, len(body)), (187, 28))
            mode, sub, players, balance, npc, npc_judge, count = struct.unpack_from("<HBIBIBB", body)
            self.assertEqual((mode, sub, players, count), (27, 1, 6400 + sum(tour.bot_scores.values()), 1))
            self.assertTrue(1 <= balance <= 100 and npc_judge in range(5))
            # WOW vs WOW mantiene balance sin bajarlo y empata en el incremento; WOW vs BIEN sube rojo y suma menos al NPC.
            from unittest.mock import patch as _patch
            tour2 = room_runtime.RoomSession(catalog, mode=27, songs_path=songs_path, bot_count=0)
            tour2.start()
            pkt_wow = struct.pack("<HBIHHBfHH", 27, 1, 10000, 0x0132, 2, 4, 0.5, 0, 0)[:18]
            with _patch.object(tour2.rng, "choices", return_value=[3]):
                [(_, b_win)] = tour2.handle(186, pkt_wow, slot=0)
            _, _, p1, bal1, n1, nj1, _ = struct.unpack_from("<HBIBIBB", b_win)
            self.assertEqual((nj1, n1), (3, 7500))
            self.assertGreater(p1, n1)
            self.assertGreater(bal1, 50)
            with _patch.object(tour2.rng, "choices", return_value=[4]):
                [(_, b_tie)] = tour2.handle(186, pkt_wow, slot=0)
            _, _, p2, bal2, n2, nj2, _ = struct.unpack_from("<HBIBIBB", b_tie)
            self.assertEqual((nj2, n2 - n1, bal2), (4, 10000, bal1))
            pkt_bien = struct.pack("<HBIHHBfHH", 27, 1, 7500, 0x0132, 2, 3, 1.0, 0, 0)[:18]
            with _patch.object(tour2.rng, "choices", return_value=[4]):
                [(_, b_loss)] = tour2.handle(186, pkt_bien, slot=0)
            _, _, p3, bal3, n3, nj3, _ = struct.unpack_from("<HBIBIBB", b_loss)
            self.assertEqual((nj3, n3 - n2), (4, 10000))
            self.assertLess(bal3, bal2)
            self.assertEqual(struct.unpack_from("<BIHHB", body, 14), (0, 6400, 0x0132, 2, 4))

    def test_ladder_sub1_rung_beat_reward_and_bots(self):
        import json, struct
        from servidor.juego import room_runtime
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            songs_path = Path(d) / "songs.json"
            songs_path.write_text(json.dumps([{"ID": 2124, "BPM": 120, "StartDelayTime": 0, "Second": 120}]), encoding="utf-8")
            catalog = mock.Mock(entries={"0:2124": {}})
            lad = room_runtime.RoomSession(catalog, mode=21, songs_path=songs_path, bot_count=2)
            lad.start()
            # 186 21/1 antes del 89 se acepta sin error y el 89 siguiente no duplica el intro.
            # Va solo a quien la pide: repartida a la sala cierra a los demas (test_reparacion2_escalera).
            self.assertEqual(lad.handle(186, struct.pack("<HB", 21, 1), slot=0), [])
            [(intro_id, intro)] = lad.only_sender
            self.assertEqual((intro_id, intro[:3]), (187, struct.pack("<HB", 21, 1)))
            self.assertEqual(lad.handle(89, b"", slot=0), [(90, bytes(4))])
            # Nota WOW -> habilita lapiz -> colocar peldano da tipoBonus 1 (Beat) y suma a pair_beat.
            [(pid5, body5)] = lad.handle(186, struct.pack("<HBIHHHBfBH", 21, 5, 5000, 0, 0, 0, 4, 0.5, 0, 0), slot=0)
            self.assertEqual((pid5, struct.unpack_from("<HBBI", body5)), (187, (21, 5, 0, 5000)))
            a = 1 if lad.teams[0] == 1 else 25
            [(pid3, body3)] = lad.handle(186, struct.pack("<HBBBBBB", 21, 2, 0, a, 0, a, 1), slot=0)
            self.assertEqual((pid3, body3[9]), (187, 1))
            beat_bonus, = struct.unpack_from("<H", body3, 10)
            self.assertIn(beat_bonus, room_runtime.LADDER_RUNG_BEATS)
            self.assertEqual(lad.pair_beat[0], beat_bonus)
            lad.bot_clock = 0.0
            bot_pkts = lad.tick_bots(now=4.5)
            self.assertTrue(bot_pkts)
            self.assertTrue(all(p == 187 and len(b) == 19 and b[:3] == b"\x15\x00\x05" for p, b in bot_pkts))

    def test_wow_fighter_initial_stars_uy_safe_and_f1_even_steal(self):
        import json, struct
        from servidor.juego import room_runtime
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            songs_path = Path(d) / "songs.json"
            songs_path.write_text(json.dumps([{"ID": 2124, "BPM": 120, "StartDelayTime": 0, "Second": 120}]), encoding="utf-8")
            catalog = mock.Mock(entries={"0:2124": {}})
            wf = room_runtime.RoomSession(catalog, mode=23, songs_path=songs_path, bot_count=2)
            wf.start()
            pkts_89 = wf.handle(89, b"", slot=0)
            self.assertEqual(pkts_89[0], (90, bytes(4)))
            init_pid, init_body = pkts_89[1]
            self.assertEqual((init_pid, init_body[3]), (187, 3))
            for idx in range(3):
                rec = init_body[4 + idx * 24:4 + (idx + 1) * 24]
                self.assertEqual(struct.unpack_from("<Hi", rec, 18), (100, 0))
            # Paquete 0xFF (progreso/frase) con f=1: ni quita estrellas ni emite BONE_RSTAR impar.
            tick_f1 = struct.pack("<HBIHBHHBfB", 23, 1, 0, 0, 100, 0xFFFF, 0, 0xFF, 1.0, 1)
            [(pid, body)] = wf.handle(186, tick_f1, slot=0)
            self.assertEqual((pid, body[3]), (187, 1))
            self.assertEqual(struct.unpack_from("<Hi", body[4:], 18), (100, 0))
            # Ambos bots sacan BIEN (3) y solo el humano saca WOW (4) en locura (f=1) -> quita 2 a cada bot (+4 al humano, RSTAR_4).
            bien_tail = struct.pack("<HBHHBfB", 0, 10, 1, 0, 3, 1.5, 0)
            wf.wow_fighter_step(1, 3, bien_tail)
            wf.wow_fighter_step(2, 3, bien_tail)
            wow_f1 = struct.pack("<HBIHBHHBfB", 23, 1, 1000, 0, 100, 1, 0, 4, 2.0, 1)
            [(p, b)] = wf.handle(186, wow_f1, slot=0)
            self.assertEqual((p, b[3]), (187, 3))
            thief_rec, v1_rec, v2_rec = b[4:28], b[28:52], b[52:76]
            self.assertEqual(struct.unpack_from("<Hi", thief_rec, 18), (104, 4))
            self.assertEqual(struct.unpack_from("<Hi", v1_rec, 18), (98, -2))
            self.assertEqual(struct.unpack_from("<Hi", v2_rec, 18), (98, -2))
            # Si luego el humano saca BIEN (3) frente a bots que sacaron WOW (4), pierde 1 estrella; si tambien saca WOW, no pierde.
            wf.wow_fighter_step(1, 4, bien_tail)
            wf.wow_fighter_step(2, 4, bien_tail)
            bien_pkt = struct.pack("<HBIHBHHBfB", 23, 1, 500, 0, 100, 2, 0, 3, 2.5, 0)
            [(p_lost, b_lost)] = wf.handle(186, bien_pkt, slot=0)
            self.assertEqual((p_lost, b_lost[3]), (187, 2))
            self.assertEqual(wf.mode_state["stars"][0], 103)
            wf.bot_clock = 0.0
            bot_pkts = wf.tick_bots(now=4.5)
            self.assertTrue(bot_pkts)
            self.assertTrue(all(p == 187 and b[:3] == b"\x17\x00\x01" for p, b in bot_pkts))


class MusicPorterTests(unittest.TestCase):
    def test_find_compatible_packets_exact_and_codebook_splice(self):
        from herramientas.music_porter import find_compatible_packets
        donor_path = Path("17tp_2.ogg.spak")
        prefix = b"P" * 400
        anchor = bytes(range(64))
        tail_donor = anchor + b"XYZ" + b"T" * 120
        donors = [(donor_path, [b"id", b"com", prefix + tail_donor])]

        exact = find_compatible_packets(donors, tail_donor)
        self.assertEqual(len(exact), 1)
        self.assertEqual(exact[0][2], "matching_setup_suffix")
        self.assertEqual(exact[0][1][2], prefix + tail_donor)

        snb_suffix = anchor + b"ABC" + b"T" * 120
        spliced = find_compatible_packets(donors, snb_suffix)
        self.assertEqual(len(spliced), 1)
        self.assertEqual(spliced[0][2], "spliced_setup_codebook")
        self.assertEqual(spliced[0][1][2], prefix + snb_suffix)

        self.assertEqual(find_compatible_packets(donors, b"wrong" + anchor), [])

    def test_update_soundhashtable_hashes_preserves_other_rows(self):
        from herramientas.music_porter import update_soundhashtable_hashes
        body = (
            'ID;PSCALC3\r\n'
            'C;X1;Y1;K"Filename"\r\n'
            'C;X2;Y1;K"MD5"\r\n'
            'C;X1;Y2;K"bkg995.snb"\r\n'
            'C;X2;Y2;K"oldhash"\r\n'
            'C;X1;Y3;K"bkg1000.snb"\r\n'
            'C;X2;Y3;K"keephash"\r\n'
        )
        updated = update_soundhashtable_hashes(body, {"bkg995.snb": "newhash"})
        self.assertIn('C;X2;Y2;K"newhash"\r\n', updated)
        self.assertIn('C;X2;Y3;K"keephash"\r\n', updated)


    def test_find_compatible_packets_anchor_repeated_earlier(self):
        from herramientas.music_porter import find_compatible_packets
        anchor = bytes(range(64))
        donor_setup = b"P" * 50 + anchor + b"Q" * 50 + anchor + b"XYZ" + b"T" * 120
        snb_suffix = anchor + b"ABC" + b"T" * 120
        [(_, packets, method)] = find_compatible_packets([(Path("d.ogg"), [b"id", b"com", donor_setup])], snb_suffix)
        self.assertEqual((method, packets[2]), ("spliced_setup_codebook", donor_setup[:-len(snb_suffix)] + snb_suffix))


class MusicPorterRepairTests(unittest.TestCase):
    """Reparar canciones en el overlay sin el juego: tablas en texto plano y sin cifrado."""

    HEADER = ("ID", "Title", "Artist", "Difficulty", "BPM", "FileName", "SoundSourceSN")

    def setUp(self):
        from herramientas import music_porter as mp
        self.mp = mp
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.overlay = self.root / "overlay"
        (self.overlay / "PARAM").mkdir(parents=True)
        (self.overlay / "Sound" / "BKG").mkdir(parents=True)
        for target, fake in (("decode_spak_table", lambda path, exe: (b"", path.read_text(encoding="utf-8"), "utf-8")),
                             ("encode_spak_table", lambda prefix, text, exe, encoding="utf-8": text.encode(encoding)),
                             ("encrypt_ogg_to_snb", lambda ogg, exe: (b"SNB" + ogg, "aa", "bb"))):
            patcher = patch.object(mp, target, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def sylk(self, rows):
        lines = ["ID;PWXL;N;E"]
        for y, row in enumerate(rows, 1):
            for x, value in enumerate(row, 1):
                cell = f"K{value}" if (y > 1 and x in self.mp.NUMERIC_MUSIC_COLS) else f'K"{value}"'
                lines.append(f"C;Y{y};X{x};{cell}")
        return "\r\n".join(lines) + "\r\nE\r\n"

    def install(self, rows, hashes, catalog=None, files=()):
        (self.overlay / "PARAM" / "musictable.slk.spak").write_text(self.sylk([self.HEADER, *rows]), encoding="utf-8")
        (self.overlay / "PARAM" / "soundhashtable.slk.spak").write_text(
            self.sylk([("Filename", "MD5"), *hashes.items()]), encoding="utf-8")
        for name in files:
            (self.overlay / "Sound" / "BKG" / name).write_bytes(b"original")
        self.ctx = {"overlay": self.overlay, "target_exe": self.root / "x.exe", "catalog": {"entries": dict(catalog or {})},
                    "settings": {}, "server_root": self.root, "songs_path": self.root / "songs.json",
                    "catalog_path": self.root / "catalog.json", "settings_path": self.root / "settings.json"}
        self.ctx["songs_path"].write_text("[]", encoding="utf-8")

    def item(self, *row):
        header = {i: name for i, name in enumerate(self.HEADER, 1)}
        return header, {i: str(v) for i, v in enumerate(row, 1)}, b"OggS" + bytes(2000)

    def musictable(self):
        return (self.overlay / "PARAM" / "musictable.slk.spak").read_text(encoding="utf-8")

    def test_repairs_missing_catalog_entry_and_songs_json(self):
        self.install([(100, "Tema", "Autor", 1, 120, "a01", 100)], {"a01.snb": "h"}, files=["a01.snb"])
        before = self.musictable()
        [result] = self.mp._apply_ogg_songs_to_overlay(self.ctx, [self.item(100, "Tema", "Autor", 1, 120, "a01", 100)])
        self.assertEqual((result["status"], result["id"]), ("repaired", 100))
        self.assertIn("0:100", self.ctx["catalog"]["entries"])
        self.assertEqual(self.musictable(), before)
        songs = json.loads(self.ctx["songs_path"].read_text(encoding="utf-8"))
        self.assertEqual([s["ID"] for s in songs], [100])

    def test_same_title_and_id_from_other_artist_is_a_new_song(self):
        self.install([(100, "Tema", "Autor", 1, 120, "a01", 100)], {"a01.snb": "h"},
                     catalog={"0:100": {"filename": "a01.snb", "header_hex": "", "key_hex": ""}}, files=["a01.snb"])
        [result] = self.mp._apply_ogg_songs_to_overlay(self.ctx, [self.item(100, "Tema", "Otro", 1, 120, "b01", 100)])
        self.assertEqual(result["status"], "imported")
        self.assertNotEqual(result["id"], 100)
        self.assertEqual((self.overlay / "Sound" / "BKG" / "a01.snb").read_bytes(), b"original")

    def test_does_not_repair_audio_shared_with_another_song(self):
        self.install([(100, "Tema", "Autor", 1, 120, "s01", 100), (101, "Otro", "Gente", 1, 120, "s01", 100)],
                     {"s01.snb": "h"}, files=["s01.snb"])
        [result] = self.mp._apply_ogg_songs_to_overlay(self.ctx, [self.item(100, "Tema", "Autor", 1, 120, "s01", 100)])
        self.assertEqual(result["status"], "shared_audio")
        self.assertEqual((self.overlay / "Sound" / "BKG" / "s01.snb").read_bytes(), b"original")
        self.assertEqual(self.ctx["catalog"]["entries"], {})


    def test_imported_songs_take_the_source_of_their_own_audio(self):
        # El SoundSourceSN del donador (999, 500) numera SU tabla: el cliente busca esa fila (0x00405ea9) y toma su
        # audio (0x00819799). Las dos dificultades del tema nuevo apuntan a la primera de ellas.
        self.install([(100, "Tema", "Autor", 1, 120, "a01", 100)], {"a01.snb": "h"},
                     catalog={"0:100": {"filename": "a01.snb", "header_hex": "", "key_hex": ""}}, files=["a01.snb"])
        results = self.mp._apply_ogg_songs_to_overlay(self.ctx, [self.item(300, "Nuevo", "Gente", 1, 120, "n01", 999),
                                                                 self.item(301, "Nuevo", "Gente", 2, 120, "n01", 500)])
        ids = [r["id"] for r in results]
        rows = {r[1]: r for r in self.mp.sylk_rows(self.musictable())[1:]}
        self.assertEqual([rows[str(i)][7] for i in ids], [str(ids[0])] * 2)
        self.assertEqual(rows["100"][7], "100")
        self.assertEqual(self.mp.fix_sound_sources(self.musictable())[1], [])

    def test_reads_cells_whose_column_comes_from_the_format_record(self):
        # Asi vienen 131 canciones de Love Space: C;K sin X, detras de un F; que fija la columna.
        text = "\r\n".join(['C;Y2;X1;K2744', 'C;X17;K"382,382"', 'F;SM39;X18', 'C;K"511,511"', 'F;SM39;X19',
                            'C;K"611;;611"', 'C;X23;K7', 'F;Y3;X2', 'C;K"otra"', 'E'])
        self.assertEqual(self.mp.sylk_rows(text), [{1: "2744", 17: "382,382", 18: "511,511", 19: "611;611", 23: "7"}, {2: "otra"}])

    def test_a_song_without_choreography_is_not_imported(self):
        header = {1: "ID", 13: "Length", 18: "MissionDanceID"}
        self.mp.check_song_bars(header, {1: "5", 13: "16,16", 18: "501,501"})
        with self.assertRaisesRegex(ValueError, "MissionDanceID"):
            self.mp.check_song_bars(header, {1: "5", 13: "16,16", 18: ""})

    def test_fix_sound_sources_points_each_song_to_its_own_audio(self):
        text = self.sylk([self.HEADER, (1, "A", "x", 1, 120, "a", 9), (2, "A", "x", 2, 120, "a", 1),
                          (3, "B", "y", 1, 120, "b", 1), (4, "C", "z", 1, 120, "c", 4)])
        fixed, changes = self.mp.fix_sound_sources(text)
        # 1 apunta a una fila que no existe (cerraba el juego) y 3 a otra cancion (sonaba con otra musica).
        self.assertEqual(changes, [(1, 9, 1), (3, 1, 3)])
        rows = {r[1]: r[7] for r in self.mp.sylk_rows(fixed)[1:]}
        self.assertEqual(rows, {"1": "1", "2": "1", "3": "3", "4": "4"})
        self.assertEqual(sum(a != b for a, b in zip(text.split("\r\n"), fixed.split("\r\n"))), 2)
        self.assertEqual(self.mp.fix_sound_sources(fixed), (fixed, []))


class BotBalanceTests(unittest.TestCase):
    """Equilibrio con bots en Capturar WOW (23) y Torneo de batalla (27)."""

    def session(self, mode, directory):
        import json
        from unittest import mock
        from servidor.juego import bots, room_runtime
        songs = Path(directory) / "songs.json"
        songs.write_text(json.dumps([{"ID": 1, "BPM": 120, "Second": 120, "StartDelayTime": 0}]), encoding="utf-8")
        profiles = [{"name": f"B{i}", "level": 1, "accuracy": 100, "appearance": [0] * 5, "form": "Form_00_Female"} for i in range(2)]
        with mock.patch.object(bots, "validate_settings", lambda settings: {"count": 2, "profiles": profiles}):
            session = room_runtime.RoomSession(mock.Mock(entries={"0:1": {}}), mode=mode, songs_path=songs, bot_count=2)
        session.song_id = 1
        session.start()
        session.bot_clock = 0.0
        return session

    def test_wow_fighter_one_star_per_rival_wow(self):
        import struct
        with tempfile.TemporaryDirectory() as d:
            s = self.session(23, d)
            s.tick_bots(now=2.1)                     # un compas: los dos bots sacan WOW
            note = struct.pack("<HBIHBHHBfB", 23, 1, 10, 0, 0, 0xFFFF, 0, 3, 0.5, 0)
            for _ in range(10):
                s.handle(186, note, slot=0)
            # Cada WOW cobra como mucho una estrella a cada rival: 2 bots -> 2 estrellas, no una por nota.
            self.assertEqual(s.mode_state["stars"][0], 98)
            self.assertEqual((s.mode_state["stars"][1], s.mode_state["stars"][2]), (101, 101))

    def test_tournament_bot_notes_play_against_rival(self):
        import struct
        with tempfile.TemporaryDirectory() as d:
            s = self.session(27, d)
            self.assertEqual(s.tick_bots(now=20.0), [])     # contestan con las personas, no por su reloj
            judges = set()
            for note in range(1, 40):
                packets = s.handle(186, struct.pack("<HBIhHBfH", 27, 1, 1000, 1, note, 4, note * 2.0, 0), slot=0)
                self.assertEqual([p for p, _ in packets], [73, 73, 187])
                judges.add(struct.unpack_from("<HBIBIBB", packets[-1][1])[5])
            self.assertGreater(s.mode_state["npc"], 0)
            self.assertGreater(len(judges), 1)

    def test_tournament_balance_clamp_is_not_stored(self):
        import struct
        with tempfile.TemporaryDirectory() as d:
            s = self.session(27, d)
            s.mode_state.update(balance=30, npc=0)
            s.scores[0] = 5000
            body = s.tournament_packet(0, 5000, bytes(9), 2)
            self.assertEqual(struct.unpack_from("<HBIB", body)[3], 51)   # se envia del lado de quien va ganando
            self.assertEqual(s.mode_state["balance"], 30)                # pero la barra guardada no salta


class ClothingPorterTests(unittest.TestCase):
    """Importacion, resolucion de assets 3D/texturas/iconos y empaquetado ZIP de ropa."""

    @staticmethod
    def _qpack(name: str, payload: bytes) -> bytes:
        import struct
        name_bytes = name.encode("ascii")[:511].ljust(512, b"\0")
        header = b"QPACK\0\0\0\0\0" + struct.pack("<I", 1) + b"\0" * 7
        offset = 21 + 520
        entry = name_bytes + struct.pack("<II", len(payload), offset)
        return header + entry + payload

    def test_sylk_f_positioning_and_asset_resolution(self):
        from herramientas import clothing_porter as cp
        sylk = (
            "ID;PWXL;N;E\r\n"
            "B;Y2;X30;D0 0 1 29\r\n"
            'C;Y1;X1;K"iItemSN"\r\n'
            'C;X2;K"strItemName"\r\n'
            'C;X3;K"strFileName"\r\n'
            'C;X11;K"byClass"\r\n'
            "C;Y2;X1;K10\r\n"
            'F;SM1;X3\r\n'
            'C;K"F2SetTest"\r\n'
            'C;X11;K"Form_01_Female"\r\n'
            "E\r\n"
        )
        parsed = cp.sylk_rows(sylk)
        self.assertEqual(parsed[1][3], "F2SetTest")
        updated = cp.update_sylk_bounds(sylk, 5, 30)
        self.assertIn("B;Y5;X30;D0 0 4 29", updated)

        with tempfile.TemporaryDirectory() as d:
            media = Path(d) / "MediaPath"
            (media / "Avatar/Set/Mesh/Female").mkdir(parents=True)
            (media / "Avatar/Set/Texture/Female").mkdir(parents=True)
            (media / "UI/SetItemImage").mkdir(parents=True)
            (media / "UI/Popup/SetItemPopup").mkdir(parents=True)
            (media / "Avatar/Set/Mesh/Female/f2settest.gb.spak").write_bytes(
                self._qpack("f2settest.gb", b"GwFileFormat\0\0F2SetTest_1.dds\0PT_nude_female2_0001.dds\0")
            )
            (media / "Avatar/Set/Texture/Female/f2settest_1.dds.spak").write_bytes(self._qpack("f2settest_1.dds", b"DDS"))
            (media / "UI/SetItemImage/f2settest.png.spak").write_bytes(self._qpack("f2settest.png", b"\x89PNG"))
            (media / "UI/Popup/SetItemPopup/f2settest_set.png.spak").write_bytes(self._qpack("f2settest_set.png", b"\x89PNG"))

            idx = cp.MediaIndex(media)
            res = cp.resolve_item_assets(9, {"strFileName": "F2SetTest", "byClass": "Form_01_Female", "eGender": "Female"}, idx)
            rels = {str(p).replace("\\", "/") for p in res["files"]}
            self.assertTrue(res["has_mesh"])
            self.assertTrue(res["has_icon"])
            self.assertEqual(rels, {
                "Avatar/Set/Mesh/Female/f2settest.gb.spak",
                "Avatar/Set/Texture/Female/f2settest_1.dds.spak",
                "UI/SetItemImage/f2settest.png.spak",
                "UI/Popup/SetItemPopup/f2settest_set.png.spak",
            })

    def test_clothing_import_zip_roundtrip_and_collision_reassign(self):
        from herramientas import clothing_porter as cp
        hdr = [
            "iItemSN", "strItemName", "strFileName", "strDesc", "eGender",
            "ePart_Head", "ePart_Face", "ePart_Tunic", "ePart_Pants", "ePart_Shoes",
            "byClass", "bSellEnable", "byCondition", "byPriceType", "strBuyDate",
            "iPrice_Day", "iPrice_Week", "iPrice_Month", "iPrice_Indefinite", "iFixedPrice",
            "Heart", "byDay", "byMonth", "wYear", "ePart_eGender_ePart_Style",
            "MD_Recommend", "bMovementItem", "CollectionRare", "BoneFilename", "AniFilename",
        ]

        def make_set_sylk(rows_data):
            lines = ["ID;PWXL;N;E", f"B;Y{len(rows_data) + 1};X30;D0 0 {len(rows_data)} 29"]
            lines.extend(cp.format_sylk_row(1, {i: h for i, h in enumerate(hdr, 1)}, 30, set()))
            for y, r in enumerate(rows_data, 2):
                lines.extend(cp.format_sylk_row(y, r, 30, cp.CLOTHING_KINDS[9]["numeric_cols"]))
            return "\r\n".join(lines) + "\r\nE\r\n"

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src, dst = root / "src", root / "dst"
            for base, fn, sn in ((src, "F2SetDonor", "10"), (dst, "F2SetExist", "10")):
                (base / "MediaPath/PARAM").mkdir(parents=True)
                (base / "MediaPath/Avatar/Set/Mesh/Female").mkdir(parents=True)
                (base / "MediaPath/Avatar/Set/Texture/Female").mkdir(parents=True)
                (base / "MediaPath/UI/SetItemImage").mkdir(parents=True)
                (base / "LoveRitmo.exe").write_bytes(b"exe")
                row = {
                    1: sn, 2: f"Nombre_{fn}", 3: fn, 4: "Desc", 5: "Female",
                    6: "0", 7: "0", 8: "1", 9: "1", 10: "0",
                    11: "Form_01_Female", 12: "Yes", 13: "Default", 14: "Cash", 15: "ALL",
                    16: "100", 17: "200", 18: "400", 19: "1200", 20: "100",
                    21: "No", 22: "1", 23: "1", 24: "2020", 25: "F_Set_Cute",
                    26: "MD_Default", 27: "No", 28: "No", 29: "", 30: "",
                }
                (base / "MediaPath/PARAM/itemtable_set.slk.spak").write_text(make_set_sylk([row]), encoding="utf-8")
                (base / f"MediaPath/Avatar/Set/Mesh/Female/{fn.lower()}.gb.spak").write_bytes(
                    self._qpack(f"{fn.lower()}.gb", f"GwFileFormat\0{fn}_1.dds\0".encode("ascii"))
                )
                (base / f"MediaPath/Avatar/Set/Texture/Female/{fn.lower()}_1.dds.spak").write_bytes(b"tex")
                (base / f"MediaPath/UI/SetItemImage/{fn.lower()}.png.spak").write_bytes(self._qpack(f"{fn.lower()}.png", b"\x89PNG"))

            pkg = root / "ropa.zip"
            with patch.object(cp, "decode_spak_table", lambda p, e, use_cache=True: (bytearray(), Path(p).read_text(encoding="utf-8"), "utf-8")), \
                 patch.object(cp, "encode_spak_table", lambda pfx, txt, e, enc="utf-8": txt.encode("utf-8")):
                exp = cp.export_clothing_package(pkg, 9, [10], "client", source_root=src)
                self.assertEqual(exp["items"], 1)
                self.assertGreaterEqual(exp["assets"], 3)
                insp = cp.inspect_clothing_package(pkg, dst)
                self.assertEqual(insp["items"][0]["state"], "Colisión SN (se reasignará)")
                imp = cp.import_clothing_package(pkg, dst, force_new_condition=True)
                self.assertEqual(imp[0]["status"], "imported")
                self.assertEqual(imp[0]["sn"], 11)
                self.assertTrue((dst / "MediaPath/Avatar/Set/Mesh/Female/f2setdonor.gb.spak").is_file())
                self.assertTrue((dst / "MediaPath/UI/SetItemImage/f2setdonor.png.spak").is_file())
                _, recs, *_ = cp.load_clothing_catalog(dst / "MediaPath", dst / "LoveRitmo.exe", 9)
                self.assertEqual([r["sn"] for r in recs], [10, 11])
                self.assertEqual(recs[1]["condition"], "New")

                # Un SN de donador con salto (ej. 500 despues de 11) tambien debe asignarse contiguo (12)
                row_gap = dict(recs[0]["row"])
                row_gap[1], row_gap[3], row_gap[2] = "500", "F2SetGap500", "Set con salto"
                gap_res = cp._apply_items_to_target(
                    dst, 9, [{"sn": 500, "file": "F2SetGap500", "name": "Set con salto", "avatar_class": "Form_01_Female", "row": row_gap, "files": []}],
                    lambda _rel: None,
                )
                self.assertEqual(gap_res[0]["sn"], 12)
                self.assertTrue(gap_res[0]["reassigned"])


    def test_single_clothes_keep_the_donor_number(self):
        # Ropa suelta (1): el cliente indexa SN -> fila con una lista que crece hasta el SN mas alto (R 0x007FCCD9),
        # asi que se conserva el SN del donador. Control al reves: los conjuntos (9) siguen contiguos (500 -> 12, arriba).
        from herramientas import clothing_porter as cp
        hdr = ["iItemSN", "strItemName", "strFileName", "strDesc", "eGender", "ePart", "byClass", "bSellEnable",
               "byCondition", "byPriceType", "strBuyDate", "iPrice_Day", "iPrice_Week", "iPrice_Month",
               "iPrice_Indefinite", "iFixedPrice", "Heart", "byDay", "byMonth", "wYear", "ePart_eGender_ePart_Style",
               "MD_Recommend", "bMovementItem", "CollectionRare", "BoneFilename", "AniFilename"]

        def fila(sn, fn):
            return {1: str(sn), 2: f"N_{fn}", 3: fn, 4: "D", 5: "Female", 6: "Head", 7: "Form_01_Female", 8: "Yes",
                    9: "Default", 10: "Cash", 11: "ALL", 12: "100", 13: "200", 14: "400", 15: "1200", 16: "100",
                    17: "No", 18: "1", 19: "1", 20: "2020", 21: "F_Head_Long", 22: "MD_Default", 23: "No", 24: "No",
                    25: "", 26: ""}

        with tempfile.TemporaryDirectory() as d:
            dst = Path(d)
            (dst / "MediaPath/PARAM").mkdir(parents=True)
            (dst / "LoveRitmo.exe").write_bytes(b"exe")
            lines = ["ID;PWXL;N;E", "B;Y2;X26;D0 0 1 25"]
            lines.extend(cp.format_sylk_row(1, {i: h for i, h in enumerate(hdr, 1)}, 26, set()))
            lines.extend(cp.format_sylk_row(2, fila(10, "FHeadUno"), 26, cp.CLOTHING_KINDS[1]["numeric_cols"]))
            (dst / "MediaPath/PARAM/itemtable.slk.spak").write_text("\r\n".join(lines) + "\r\nE\r\n", encoding="utf-8")
            with patch.object(cp, "decode_spak_table", lambda p, e, use_cache=True: (bytearray(), Path(p).read_text(encoding="utf-8"), "utf-8")), \
                 patch.object(cp, "encode_spak_table", lambda pfx, txt, e, enc="utf-8": txt.encode("utf-8")):
                res = cp._apply_items_to_target(dst, 1, [
                    {"sn": 500, "file": "FHeadDos", "name": "N_FHeadDos", "avatar_class": "Form_01_Female", "row": fila(500, "FHeadDos"), "files": []},
                    {"sn": 10, "file": "FHeadTres", "name": "N_FHeadTres", "avatar_class": "Form_01_Female", "row": fila(10, "FHeadTres"), "files": []},
                ], lambda _rel: None)
                self.assertEqual([(r["sn"], r["reassigned"]) for r in res], [(500, False), (501, True)])

    def test_las_que_le_faltan_al_servidor_son_las_del_cliente_que_no_tiene(self):
        # El overlay se queda atras cuando se reparte un cliente con ropa que nunca se instalo aca: la tienda la dibuja
        # el cliente con sus propias tablas, asi que esas prendas se ven, pero al comprarlas shop.check las rechaza con
        # 'tipo_o_item_desconocido' porque no estan en el catalogo. Esto es lo que dice cuales faltan.
        from herramientas import clothing_porter as cp
        hdr = ["iItemSN", "strItemName", "strFileName", "strDesc", "eGender", "ePart", "byClass", "bSellEnable",
               "byCondition", "byPriceType", "strBuyDate", "iPrice_Day", "iPrice_Week", "iPrice_Month",
               "iPrice_Indefinite", "iFixedPrice", "Heart", "byDay", "byMonth", "wYear", "ePart_eGender_ePart_Style",
               "MD_Recommend", "bMovementItem", "CollectionRare", "BoneFilename", "AniFilename"]

        def fila(sn, fn):
            return {1: str(sn), 2: f"N_{fn}", 3: fn, 4: "D", 5: "Female", 6: "Head", 7: "Form_01_Female", 8: "Yes",
                    9: "Default", 10: "Cash", 11: "ALL", 12: "100", 13: "200", 14: "400", 15: "1200", 16: "100",
                    17: "No", 18: "1", 19: "1", 20: "2020", 21: "F_Head_Long", 22: "MD_Default", 23: "No", 24: "No",
                    25: "", 26: ""}

        def tabla(ruta, filas):
            lineas = ["ID;PWXL;N;E", f"B;Y{len(filas) + 1};X26;D0 0 {len(filas)} 25"]
            lineas.extend(cp.format_sylk_row(1, {i: h for i, h in enumerate(hdr, 1)}, 26, set()))
            for y, f in enumerate(filas, 2):
                lineas.extend(cp.format_sylk_row(y, f, 26, cp.CLOTHING_KINDS[1]["numeric_cols"]))
            ruta.write_text("\r\n".join(lineas) + "\r\nE\r\n", encoding="utf-8")

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            src, dst = raiz / "cliente", raiz / "servidor"
            for base in (src, dst):
                (base / "MediaPath/PARAM").mkdir(parents=True)
                (base / "LoveRitmo.exe").write_bytes(b"exe")
            todas = [fila(10, "FHeadUno"), fila(11, "FHeadDos"), fila(500, "FHeadTres")]
            tabla(src / "MediaPath/PARAM/itemtable.slk.spak", todas)
            tabla(dst / "MediaPath/PARAM/itemtable.slk.spak", [fila(10, "FHeadUno")])
            with patch.object(cp, "decode_spak_table", lambda p, e, use_cache=True: (bytearray(), Path(p).read_text(encoding="utf-8"), "utf-8")):
                # Ordenadas, y sin las que el servidor ya tiene.
                self.assertEqual(cp.sns_que_faltan(dst, src, 1), [11, 500])
                # Con el servidor al dia no falta ninguna: la orden no debe importar nada.
                tabla(dst / "MediaPath/PARAM/itemtable.slk.spak", todas)
                self.assertEqual(cp.sns_que_faltan(dst, src, 1), [])

    def test_import_client_faltantes_las_instala_todas_por_tandas(self):
        # --faltantes con --tanda: cada pasada escribe lo suyo, porque los archivos de una pasada se juntan en memoria
        # antes de copiarlos y la ropa que le falta a un servidor pesa gigas. Al final tienen que estar todas.
        import contextlib
        import io
        from herramientas import clothing_porter as cp
        hdr = ["iItemSN", "strItemName", "strFileName", "strDesc", "eGender", "ePart", "byClass", "bSellEnable",
               "byCondition", "byPriceType", "strBuyDate", "iPrice_Day", "iPrice_Week", "iPrice_Month",
               "iPrice_Indefinite", "iFixedPrice", "Heart", "byDay", "byMonth", "wYear", "ePart_eGender_ePart_Style",
               "MD_Recommend", "bMovementItem", "CollectionRare", "BoneFilename", "AniFilename"]

        def fila(sn, fn):
            return {1: str(sn), 2: f"N_{fn}", 3: fn, 4: "D", 5: "Female", 6: "Head", 7: "Form_01_Female", 8: "Yes",
                    9: "Default", 10: "Cash", 11: "ALL", 12: "100", 13: "200", 14: "400", 15: "1200", 16: "100",
                    17: "No", 18: "1", 19: "1", 20: "2020", 21: "F_Head_Long", 22: "MD_Default", 23: "No", 24: "No",
                    25: "", 26: ""}

        def tabla(ruta, filas):
            lineas = ["ID;PWXL;N;E", f"B;Y{len(filas) + 1};X26;D0 0 {len(filas)} 25"]
            lineas.extend(cp.format_sylk_row(1, {i: h for i, h in enumerate(hdr, 1)}, 26, set()))
            for y, f in enumerate(filas, 2):
                lineas.extend(cp.format_sylk_row(y, f, 26, cp.CLOTHING_KINDS[1]["numeric_cols"]))
            ruta.write_text("\r\n".join(lineas) + "\r\nE\r\n", encoding="utf-8")

        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            src, dst = raiz / "cliente", raiz / "servidor"
            for base in (src, dst):
                (base / "MediaPath/PARAM").mkdir(parents=True)
                (base / "LoveRitmo.exe").write_bytes(b"exe")
            tabla(src / "MediaPath/PARAM/itemtable.slk.spak",
                  [fila(10, "FHeadUno"), fila(11, "FHeadDos"), fila(12, "FHeadTres"), fila(13, "FHeadCuatro")])
            tabla(dst / "MediaPath/PARAM/itemtable.slk.spak", [fila(10, "FHeadUno")])
            orden = ["clothing_porter.py", "import-client", "--server", str(dst), "--source", str(src),
                     "--kind", "1", "--faltantes", "--tanda", "1"]
            with patch.object(cp, "decode_spak_table", lambda p, e, use_cache=True: (bytearray(), Path(p).read_text(encoding="utf-8"), "utf-8")), \
                 patch.object(cp, "encode_spak_table", lambda pfx, txt, e, enc="utf-8": txt.encode("utf-8")):
                with patch.object(sys, "argv", orden), contextlib.redirect_stdout(io.StringIO()) as salida:
                    self.assertEqual(cp.main(), 0)
                self.assertIn("tanda 3 de 3", salida.getvalue())
                _, recs, *_ = cp.load_clothing_catalog(dst / "MediaPath", dst / "LoveRitmo.exe", 1)
                self.assertEqual([r["sn"] for r in recs], [10, 11, 12, 13])
                # Y volver a correrlo no duplica nada: ya no falta ninguna.
                with patch.object(sys, "argv", orden), contextlib.redirect_stdout(io.StringIO()) as otra:
                    self.assertEqual(cp.main(), 0)
                self.assertIn("no le falta ninguna", otra.getvalue())


    # --- condicion: la unica palanca que mueve una prenda de seccion en la tienda ---

    HDR_ROPA = ["iItemSN", "strItemName", "strFileName", "strDesc", "eGender", "ePart", "byClass", "bSellEnable",
                "byCondition", "byPriceType", "strBuyDate", "iPrice_Day", "iPrice_Week", "iPrice_Month",
                "iPrice_Indefinite", "iFixedPrice", "Heart", "byDay", "byMonth", "wYear",
                "ePart_eGender_ePart_Style", "MD_Recommend", "bMovementItem", "CollectionRare", "BoneFilename",
                "AniFilename"]

    @classmethod
    def _fila_ropa(cls, sn, fn, condicion="Default"):
        return {1: str(sn), 2: f"N_{fn}", 3: fn, 4: "D", 5: "Female", 6: "Head", 7: "Form_01_Female", 8: "Yes",
                9: condicion, 10: "Cash", 11: "ALL", 12: "100", 13: "200", 14: "400", 15: "1200", 16: "100",
                17: "No", 18: "1", 19: "1", 20: "2020", 21: "F_Head_Long", 22: "MD_Default", 23: "No", 24: "No",
                25: "", 26: ""}

    @classmethod
    def _escribir_tabla(cls, ruta, filas, salto="\r\n"):
        from herramientas import clothing_porter as cp
        lineas = ["ID;PWXL;N;E", f"B;Y{len(filas) + 1};X26;D0 0 {len(filas)} 25"]
        lineas.extend(cp.format_sylk_row(1, {i: h for i, h in enumerate(cls.HDR_ROPA, 1)}, 26, set()))
        for y, f in enumerate(filas, 2):
            lineas.extend(cp.format_sylk_row(y, f, 26, cp.CLOTHING_KINDS[1]["numeric_cols"]))
        ruta.write_bytes((salto.join(lineas) + salto + "E" + salto).encode("utf-8"))

    def _servidor_falso(self, carpeta, filas, salto="\r\n"):
        (carpeta / "MediaPath/PARAM").mkdir(parents=True)
        (carpeta / "LoveRitmo.exe").write_bytes(b"exe")
        self._escribir_tabla(carpeta / "MediaPath/PARAM/itemtable.slk.spak", filas, salto)
        return carpeta / "MediaPath/PARAM/itemtable.slk.spak"

    def test_condicion_cambia_solo_esa_celda_y_deja_el_resto_igual(self):
        # La tienda no ordena: reparte las prendas en secciones por condicion y dentro de cada una respeta el orden de
        # la tabla (analisis/pantalla/tienda_orden.md). Cambiar byCondition es lo unico que mueve una prenda de sitio,
        # y tiene que tocar esa celda y nada mas: reescribir la tabla entera le cambiaba 38 filas por su cuenta
        # (celdas finales ausentes que pasaban a cadena vacia), y la tabla real lleva 34 515 filas.
        from herramientas import clothing_porter as cp
        for salto in ("\r\n", "\n"):
            with self.subTest(salto=repr(salto)), tempfile.TemporaryDirectory() as d:
                dst = Path(d) / "servidor"
                spak = self._servidor_falso(dst, [self._fila_ropa(10, "FUno"), self._fila_ropa(11, "FDos"),
                                                  self._fila_ropa(12, "FTres"), self._fila_ropa(13, "FCuatro")], salto)
                with patch.object(cp, "decode_spak_table", lambda p, e, use_cache=True: (bytearray(), Path(p).read_text(encoding="utf-8"), "utf-8")), \
                     patch.object(cp, "encode_spak_table", lambda pfx, txt, e, enc="utf-8": txt.encode("utf-8")):
                    antes = spak.read_text(encoding="utf-8")
                    res = cp.set_clothing_condition(dst, 1, [11, 13], "New")
                    self.assertEqual(res["cambiadas"], 2)
                    self.assertEqual(res["ya_estaban"], 0)
                    despues = spak.read_text(encoding="utf-8")

                    # Mismo numero de lineas y solo dos distintas: las dos celdas pedidas.
                    a, b = antes.split("\n"), despues.split("\n")
                    self.assertEqual(len(a), len(b))
                    distintas = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
                    self.assertEqual(len(distintas), 2, f"cambiaron {len(distintas)} lineas")
                    for i in distintas:
                        self.assertIn('K"Default"', a[i])
                        self.assertIn('K"New"', b[i])
                        # El separador de linea se conserva tal cual estaba.
                        self.assertEqual(a[i].endswith("\r"), b[i].endswith("\r"))

                    # Y los valores que lee el juego son los que tienen que ser.
                    condiciones = {int(f[1]): f[9] for f in cp.sylk_rows(despues)[1:]}
                    self.assertEqual(condiciones, {10: "Default", 11: "New", 12: "Default", 13: "New"})

                    # Repetirlo no cambia nada: ya estan asi.
                    otra = cp.set_clothing_condition(dst, 1, [11, 13], "New")
                    self.assertEqual((otra["cambiadas"], otra["ya_estaban"]), (0, 2))
                    self.assertEqual(spak.read_text(encoding="utf-8"), despues)

    def test_condicion_ultimos_elige_las_de_sn_mas_alto_y_solo_ver_no_escribe(self):
        # --ultimos es la unica seleccion que se puede deducir de los datos: el SN es el orden de instalacion, asi que
        # las ultimas instaladas son las de SN mas alto. Que prendas merecen 'New' u 'Hot' lo decide una persona.
        import contextlib
        import io
        from herramientas import clothing_porter as cp
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "servidor"
            spak = self._servidor_falso(dst, [self._fila_ropa(10, "FUno"), self._fila_ropa(11, "FDos"),
                                              self._fila_ropa(12, "FTres"), self._fila_ropa(13, "FCuatro")])
            orden = ["clothing_porter.py", "condicion", "--server", str(dst), "--kind", "1",
                     "--poner", "New", "--ultimos", "2", "--solo-ver"]
            with patch.object(cp, "decode_spak_table", lambda p, e, use_cache=True: (bytearray(), Path(p).read_text(encoding="utf-8"), "utf-8")):
                antes = spak.read_bytes()
                with patch.object(sys, "argv", orden), contextlib.redirect_stdout(io.StringIO()) as salida:
                    self.assertEqual(cp.main(), 0)
                dicho = json.loads(salida.getvalue())
                self.assertEqual((dicho["prendas"], dicho["sn_primero"], dicho["sn_ultimo"]), (2, 12, 13))
                # Y dice que condicion se pisaria: 'SoldOut' seria sacar una prenda de la venta sin querer.
                self.assertEqual(dicho["condicion_actual"], {"Default": 2})
                # --solo-ver no toca un solo byte.
                self.assertEqual(spak.read_bytes(), antes)

    def test_condicion_desconocida_no_toca_la_tabla(self):
        # El enum del cliente tiene 12 valores (cargador 0x7fd2c6); cualquier otra cosa dejaria la prenda en ninguna
        # seccion de la tienda, asi que se rechaza antes de abrir la tabla.
        from herramientas import clothing_porter as cp
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "servidor"
            spak = self._servidor_falso(dst, [self._fila_ropa(10, "FUno")])
            antes = spak.read_bytes()
            with self.assertRaises(ValueError):
                cp.set_clothing_condition(dst, 1, [10], "Novedad")
            self.assertEqual(spak.read_bytes(), antes)


class ChartCreatorTests(unittest.TestCase):
    """Calculo de MissionID, autogeneracion de compases, guardado y exportacion ZIP de charts."""

    def test_mission_id_bijection_and_autogen_bars(self):
        from herramientas import chart_creator as cc
        seen = set()
        for b1 in range(5):
            for b2 in range(5):
                for b3 in range(5):
                    for b4 in range(5):
                        mid = cc.mission_id_from_beats(b1, b2, b3, b4)
                        self.assertEqual(cc.beats_from_mission_id(mid), (b1, b2, b3, b4))
                        seen.add(mid)
        self.assertEqual(len(seen), 625)
        self.assertEqual(min(seen), 1)
        self.assertEqual(max(seen), 625)

        bars = cc.auto_generate_chart(60.0, 120.0, 4.0, difficulty=7, peaks=[0.2] * 400 + [0.9] * 800, peak_dt=0.05)
        self.assertGreaterEqual(len(bars), 5)
        times = cc.compute_bar_times(bars, 120.0, 4.0)
        self.assertAlmostEqual(times[0][0], 4.0)
        self.assertLessEqual(times[-1][1], 59.0)
        cols = cc.serialize_bars_to_columns(bars)
        reparsed = cc.parse_bars_from_record(cols)
        self.assertEqual(len(reparsed), len(bars))
        self.assertEqual([b["m1"] for b in reparsed], [b["m1"] for b in bars])

    def test_save_update_and_export_zip_roundtrip(self):
        from herramientas import chart_creator as cc, music_porter as mp
        cols = (
            "ID", "Title", "Singer", "Difficulty", "BPM", "Filename", "SoundSourceSN",
            "Genre", "Popularity", "Newsong", "Second", "StartDelayTime",
            "Length", "KeyPatternID", "KeySoundID", "MissionID1", "MissionID2",
            "MissionDanceID", "MissionSuccessDanceID", "MissionFailDanceID",
            "MissionCameraID", "DanceCameraID", "CutOff",
        )
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            overlay = root / "overlay"
            (overlay / "PARAM").mkdir(parents=True)
            (overlay / "Sound/BKG").mkdir(parents=True)
            (root / "data").mkdir()
            (root / "evidence/tables").mkdir(parents=True)
            (root / "client").mkdir()
            (root / "client/LoveRitmo.exe").write_bytes(b"exe")
            (root / "local_settings.json").write_text(json.dumps({"game_root": str(root / "client"), "playable_songs": 0}), encoding="utf-8")
            (root / "data/music-catalog.json").write_text(json.dumps({"schema": 1, "media_root": str(overlay), "entries": {}}), encoding="utf-8")
            (root / "evidence/songs.json").write_text("[]", encoding="utf-8")

            mt_lines = ["ID;PWXL;N;E", "B;Y1;X23;D0 0 0 22"] + [
                (f"C;Y1;X{i};" if i == 1 else f"C;X{i};") + f'K"{c}"' for i, c in enumerate(cols, 1)
            ] + ["E"]
            sh_lines = ["ID;PWXL;N;E", 'C;Y1;X1;K"Filename"', 'C;X2;K"MD5"', "E"]
            (overlay / "PARAM/musictable.slk.spak").write_text("\r\n".join(mt_lines) + "\r\n", encoding="utf-8")
            (overlay / "PARAM/soundhashtable.slk.spak").write_text("\r\n".join(sh_lines) + "\r\n", encoding="utf-8")

            bars = [cc.default_bar(bar_index=0, m1_beats=(1, 1, 1, 1)), cc.default_bar(bar_index=1, m1_beats=(2, 2, 2, 2), is_last=True)]
            meta = {"id": 5001, "title": "Tema Custom", "singer": "Tester", "difficulty": 6, "bpm": 128, "start_delay": 1.5, "second": 90, "filename": "custom_test", "sound_source_sn": 5001}
            ogg_fake = b"OggS" + b"\x00" * 1200

            with patch.object(mp, "decode_spak_table", lambda p, e: (bytearray(), Path(p).read_text(encoding="utf-8"), "utf-8")), \
                 patch.object(mp, "encode_spak_table", lambda pfx, txt, e, enc="utf-8": txt.encode("utf-8")), \
                 patch.object(mp, "encrypt_ogg_to_snb", lambda ogg, e: (b"SNB" + ogg, "aa" * 16, "bb" * 16)):
                created = cc.save_chart_to_overlay(root, meta, bars, ogg_fake)
                self.assertEqual(created["mode"], "created")
                self.assertTrue((overlay / "Sound/BKG/custom_test.snb").is_file())

                # Editar chart existente en musictable
                bars[0]["m1"] = cc.mission_id_from_beats(3, 3, 3, 3)
                updated = cc.save_chart_to_overlay(root, {**meta, "bpm": 140}, bars)
                self.assertEqual(updated["mode"], "updated")
                songs = json.loads((root / "evidence/songs.json").read_text(encoding="utf-8"))
                self.assertEqual(len(songs), 1)
                self.assertEqual(songs[0]["BPM"], 140.0)
                self.assertTrue(songs[0]["MissionID1"].startswith(f"{cc.mission_id_from_beats(3, 3, 3, 3)},"))

                pkg = root / "chart.zip"
                cc.export_chart_zip(pkg, root, meta, bars, ogg_fake)
                insp = mp.inspect_song_package(pkg)
                self.assertEqual(len(insp["songs"]), 1)
                self.assertEqual(insp["songs"][0]["row"]["2"], "Tema Custom")

    def test_arrow_preview_bpm_recording_and_editing_helpers(self):
        from herramientas import chart_creator as cc, music_porter as mp

        bar = cc.default_bar(bar_index=0, m1_beats=(2, 0, 3, 4))
        bar["key_pattern"] = 3
        a4 = cc.sample_bar_arrows(bar, mode="4key", seed=42)
        self.assertEqual([len(x) for x in a4], [2, 0, 3, 4])
        self.assertTrue(all(1 <= code <= 4 for slot in a4 for code in slot))
        self.assertEqual(a4, cc.sample_bar_arrows(bar, mode="4key", seed=42))

        a8 = cc.sample_bar_arrows(bar, mode="8key", seed=9)
        self.assertEqual([len(x) for x in a8], [2, 0, 3, 4])
        self.assertTrue(all(1 <= code <= 8 for slot in a8 for code in slot))

        # Simular KeyPatternTable real del cliente
        with tempfile.TemporaryDirectory() as d:
            media = Path(d) / "MediaPath"
            (media / "PARAM/KeyPattern").mkdir(parents=True)
            exe = Path(d) / "LoveRitmo.exe"
            exe.write_bytes(b"exe")
            (media / "PARAM/KeyPattern/keypatterntable_4key.slk.spak").write_text("dummy", encoding="utf-8")
            (media / "PARAM/KeyPattern/keypatterntable_8key.slk.spak").write_text("dummy", encoding="utf-8")
            slk_8 = "\r\n".join([
                "ID;PWXL;N;E",
                'C;Y1;X1;K"ID"', 'C;X2;K"Key"', 'C;X3;K"1st Key"', 'C;X4;K"2nd Key"', 'C;X5;K"3rd Key"', 'C;X6;K"4th Key"',
                "C;Y2;X1;K2", "C;X2;K2", "C;X3;K7", "C;X4;K8",
                "E",
            ])
            with patch.object(mp, "decode_spak_table", lambda p, e: (bytearray(), slk_8, "utf-8")):
                pats = cc.load_key_patterns(media, exe)
            self.assertIn([7, 8], pats["8key"][2][2])

        # Deteccion aproximada de 120 BPM (pulso cada 10 pasos de 0.05s)
        peaks = [1.0 if i % 10 == 0 else 0.05 for i in range(400)]
        self.assertAlmostEqual(cc.estimate_bpm_from_peaks(peaks, peak_dt=0.05), 120.0, delta=3.0)

        # Mapeo timestamp -> (bloque, tiempo 0..3) para grabacion en vivo
        bars = [cc.default_bar(bar_index=0), cc.default_bar(bar_index=1)]
        # A 120 BPM, 16 beats = 8.0s por bloque; delay=2.0s => bloque 0 en [2..10), bloque 1 en [10..18)
        self.assertIsNone(cc.note_slot_from_timestamp(1.0, bars, 120.0, 2.0))
        self.assertEqual(cc.note_slot_from_timestamp(2.5, bars, 120.0, 2.0), (0, 0))
        self.assertEqual(cc.note_slot_from_timestamp(7.0, bars, 120.0, 2.0), (0, 2))
        self.assertEqual(cc.note_slot_from_timestamp(16.5, bars, 120.0, 2.0), (1, 3))

        # Dividir bloque y pegar patron en multiples bloques
        halves = cc.split_bar(bars[0])
        self.assertEqual([h["length"] for h in halves], [8, 8])
        tmpl = cc.default_bar(bar_index=0, m1_beats=(3, 2, 3, 2))
        tmpl["key_pattern"] = 4
        changed = cc.paste_pattern_to_bars(bars, [0, 1], tmpl)
        self.assertEqual(changed, 2)
        self.assertTrue(all(b["m1"] == tmpl["m1"] and b["key_pattern"] == 4 for b in bars))

        # Insertar chart tocando un punto exacto de la cancion (con relleno silencioso si esta despues)
        sec_bars = [cc.default_bar(bar_index=0)]  # 2.0s..10.0s @ 120 BPM
        idx_after, new_delay = cc.add_chart_section_at(sec_bars, 18.0, 120.0, 2.0)
        self.assertAlmostEqual(new_delay, 2.0)
        self.assertGreaterEqual(idx_after, 1)
        times_after = cc.compute_bar_times(sec_bars, 120.0, new_delay)
        self.assertAlmostEqual(times_after[idx_after][0], 18.0, delta=0.1)
        # Antes del primer bloque (delay=4.0s @ 120 BPM -> insertar antes sin mover el resto)
        idx_pre, d_pre = cc.add_chart_section_at(sec_bars, 0.0, 120.0, 4.0)
        self.assertEqual(idx_pre, 0)
        self.assertAlmostEqual(d_pre, 0.0, delta=0.1)

        # Grabacion exacta de flechas desde teclado + preservacion en preview
        kb_bar = cc.default_bar(bar_index=0, m1_beats=(0, 0, 0, 0))
        cc.record_arrow_in_bar(kb_bar, 0, 1, mode="4key")  # Left
        cc.record_arrow_in_bar(kb_bar, 0, 3, mode="4key")  # Right
        cc.record_arrow_in_bar(kb_bar, 2, 2, mode="4key")  # Up
        self.assertEqual(cc.beats_from_mission_id(kb_bar["m1"]), (2, 0, 1, 0))
        self.assertEqual(cc.sample_bar_arrows(kb_bar, mode="4key"), [[1, 3], [], [2], []])

        # Deteccion de primer pulso fuerte y auto-generacion con pausas sin flechas (0-0-0-0)
        silent_then_beat = [0.0] * 360 + [1.0 if i % 20 == 0 else 0.1 for i in range(640)]  # 9s silencio @ 0.025s (cubre compas 0 completo)
        d_est = cc.detect_beat_delay(silent_then_beat, peak_dt=0.025, bpm=120.0)
        self.assertGreaterEqual(d_est, 8.4)
        self.assertLessEqual(d_est, 9.6)

        with_rest = cc.auto_generate_chart(30.0, 120.0, 0.0, difficulty=5, peaks=silent_then_beat, peak_dt=0.025, include_rests=True)
        self.assertEqual(with_rest[0]["m1"], 1)  # Bloque intro silencioso sin flechas ni espacio
        collapsed, c_delay = cc.collapse_intro_rests(with_rest, 120.0, 0.0)
        self.assertGreater(c_delay, 7.5)
        self.assertGreater(collapsed[0]["m1"], 1)

        # Intro con ambiente suave (0.18 de volumen) tambien debe avanzar Delay hasta el pulso principal
        soft_intro = [0.18] * 360 + [1.0 if i % 20 == 0 else 0.25 for i in range(640)]
        self.assertGreaterEqual(cc.detect_beat_delay(soft_intro, peak_dt=0.025, bpm=120.0), 7.5)

        no_rest = cc.auto_generate_chart(30.0, 120.0, 0.0, difficulty=5, peaks=silent_then_beat, peak_dt=0.025, include_rests=False)
        self.assertGreater(no_rest[0]["m1"], 1)
        self.assertTrue(len(cc.extract_game_chart_templates(None, difficulty=5)) >= 5)


if __name__ == "__main__": unittest.main()
