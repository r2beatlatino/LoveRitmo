"""Recompensas automaticas por subir de nivel (personal, pareja, casados, dias juntos y Fam).

Cada premio se entrega por correo del sistema (MailStore.system_mail) y queda registrado de forma
idempotente en SQLite (level_rewards_claimed) para no duplicar envios si el jugador vuelve a pasar
por el mismo nivel o entra varias veces.
"""
import time

from servidor.juego import mail as mail_mod

# Emociones apilables de tienda (generalitemtable, eRelavieType DualEmotion/EffectEmotion, NoneDateType).
COUPLE_EMOTION_SNS = (26, 30, 38, 42, 48, 52, 56, 60)
SUPER_LOVE_POWER_SN = 351
SUPER_DOUBLE_POWER_SN = 246

# Parejas — tabla de ayuda "Nivel de amor" (niveles 2..20): (beats, corazones, expresiones).
COUPLE_LEVEL_REWARDS = {
    2: (5000, 0, 0),
    3: (10000, 0, 5),
    4: (30000, 5, 0),
    5: (40000, 0, 5),
    6: (50000, 0, 5),
    7: (70000, 10, 0),
    8: (80000, 0, 5),
    9: (90000, 0, 5),
    10: (100000, 25, 0),
    11: (130000, 0, 10),
    12: (150000, 50, 0),
    13: (170000, 0, 10),
    14: (200000, 0, 20),
    15: (300000, 60, 0),
    16: (500000, 0, 20),
    17: (800000, 0, 20),
    18: (1300000, 100, 20),
    19: (2000000, 0, 20),
    20: (5000000, 300, 20),
}

# Parejas — tabla de ayuda "Tiempo juntos" (dias): (beats, corazones, super_love_power).
COUPLE_DAY_REWARDS = {
    1: (5000, 5, 0),
    22: (22000, 10, 0),
    100: (100000, 25, 5),
    200: (200000, 50, 10),
    300: (300000, 75, 15),
    365: (500000, 100, 20),
}

# Casados (esposos) — tabla de ayuda "Categoria de parejas" (niveles 2..25): (exp, beats, corazones, super_love_power).
WEDDING_LEVEL_REWARDS = {
    2: (3000, 5000, 0, 0),
    3: (0, 50000, 0, 5),
    4: (5000, 0, 5, 0),
    5: (10000, 70000, 0, 0),
    6: (0, 100000, 0, 10),
    7: (12000, 0, 10, 0),
    8: (15000, 120000, 0, 0),
    9: (0, 150000, 0, 10),
    10: (17000, 0, 25, 0),
    11: (20000, 170000, 0, 0),
    12: (25000, 0, 50, 0),
    13: (30000, 200000, 0, 0),
    14: (40000, 0, 0, 15),
    15: (0, 250000, 60, 0),
    16: (50000, 300000, 0, 0),
    17: (70000, 500000, 0, 0),
    18: (0, 0, 70, 20),
    19: (100000, 500000, 0, 0),
    20: (200000, 0, 100, 0),
    21: (250000, 0, 0, 0),
    22: (250000, 0, 0, 0),
    23: (300000, 0, 0, 0),
    24: (350000, 0, 0, 0),
    25: (500000, 0, 0, 0),
}

# Fam — tabla famlevelup_rewardinfo.png (niveles 11..20): [(tipo, mapa_por_cuerpo_o_genero)].
_FAM_BODY_FALLBACK = {
    "Form_01_Male": "Form_00_Male",
    "Form_00_Female": "Form_01_Female",
}
FAM_LEVEL_REWARDS = {
    11: ((9, {
        "Form_00_Male": 658, "Form_02_Male": 659, "Form_03_Male": 660,
        "Form_01_Female": 661, "Form_02_Female": 662, "Form_03_Female": 663,
    }),),
    12: ((7, {"Male": 3590, "Female": 3591}),),
    13: ((7, {
        "Form_00_Male": 3658, "Form_02_Male": 3660, "Form_03_Male": 3656,
        "Form_01_Female": 3659, "Form_02_Female": 3661, "Form_03_Female": 3657,
    }),),
    14: ((9, {
        "Form_00_Male": 664, "Form_02_Male": 665, "Form_03_Male": 666,
        "Form_01_Female": 667, "Form_02_Female": 668, "Form_03_Female": 669,
    }),),
    15: ((7, {
        "Form_00_Male": 3626, "Form_01_Male": 3627, "Form_02_Male": 3628, "Form_03_Male": 3629,
        "Form_00_Female": 3630, "Form_01_Female": 3631, "Form_02_Female": 3632, "Form_03_Female": 3633,
    }),),
    16: ((9, {
        "Form_00_Male": 861, "Form_01_Male": 862, "Form_02_Male": 863, "Form_03_Male": 864,
        "Form_00_Female": 865, "Form_01_Female": 866, "Form_02_Female": 867, "Form_03_Female": 868,
    }),),
    17: ((7, {"Male": 3678, "Female": 3679}),),
    18: ((7, {
        "Form_00_Male": 3680, "Form_01_Male": 3681, "Form_02_Male": 3682, "Form_03_Male": 3683,
        "Form_00_Female": 3684, "Form_01_Female": 3685, "Form_02_Female": 3686, "Form_03_Female": 3687,
    }),),
    19: ((7, {
        "Form_00_Male": 3688, "Form_02_Male": 3689, "Form_03_Male": 3690,
        "Form_01_Female": 3691, "Form_02_Female": 3692, "Form_03_Female": 3693,
    }),),
    20: (
        (7, {
            "Form_00_Male": 3694, "Form_01_Male": 3695, "Form_02_Male": 3696, "Form_03_Male": 3697,
            "Form_00_Female": 3699, "Form_01_Female": 3698, "Form_02_Female": 3700, "Form_03_Female": 3701,
        }),
        (7, {
            "Form_00_Male": 3702, "Form_01_Male": 3703, "Form_02_Male": 3704, "Form_03_Male": 3705,
            "Form_00_Female": 3707, "Form_01_Female": 3706, "Form_02_Female": 3708, "Form_03_Female": 3709,
        }),
    ),
}


def _resolve_fam_sn(by_target, form):
    """Elige el SN del cuerpo del jugador o su genero si ese item solo tiene masculino/femenino."""
    gender = "Female" if str(form).endswith("_Female") else "Male"
    if form in by_target:
        return by_target[form]
    if gender in by_target:
        return by_target[gender]
    fallback = _FAM_BODY_FALLBACK.get(form)
    return by_target.get(fallback) if fallback else None


class LevelRewardStore:
    """Entrega premios de subida de nivel sin duplicarlos."""

    def __init__(self, characters, mail, clock=time.time):
        self.characters = characters
        self.mail = mail
        self.clock = clock
        self.connection = characters.connection
        with self.connection:
            self.connection.execute(
                """CREATE TABLE IF NOT EXISTS level_rewards_claimed (
                    scope TEXT NOT NULL,
                    target_id INTEGER NOT NULL,
                    level INTEGER NOT NULL,
                    PRIMARY KEY (scope, target_id, level)
                )"""
            )

    def _claim(self, scope, target_id, level):
        with self.connection:
            cur = self.connection.execute(
                "INSERT OR IGNORE INTO level_rewards_claimed (scope, target_id, level) VALUES (?, ?, ?)",
                (scope, int(target_id), int(level)),
            )
            return cur.rowcount > 0

    def _deliver_batch(self, accounts, title, text, entries):
        notices = []
        for account in accounts:
            for kind, sn, duration, quantity in entries:
                pkt = self.mail.system_mail(account, title, text, kind, sn, duration=duration, quantity=quantity)
                if pkt is not None:
                    notices.append((account, pkt))
        return notices

    def grant_personal(self, account, old_level, new_level):
        """Premios por subir de nivel personal (2..99). Devuelve [(account, packet_526)]."""
        if self.mail is None or new_level <= old_level:
            return []
        notices = []
        for lvl in range(max(2, old_level + 1), min(99, new_level) + 1):
            if not self._claim("personal", account, lvl):
                continue
            entries = [(mail_mod.BEAT, lvl * 500, 1, 1)]
            if lvl % 5 == 0:
                entries.append((mail_mod.HEARTS, lvl, 1, 1))
            if lvl % 10 == 0:
                entries.append((8, SUPER_DOUBLE_POWER_SN, 1, 1 + lvl // 20))
            title = f"Nivel personal {lvl}".encode("ascii", "ignore")
            text = f"Felicidades por alcanzar el nivel personal {lvl}.".encode("ascii", "ignore")
            notices.extend(self._deliver_batch((account,), title, text, entries))
        return notices

    def grant_couple(self, couple, old_level, new_level):
        """Premios de Nivel de amor (2..20) para ambos miembros de la pareja."""
        if self.mail is None or couple is None or new_level <= old_level:
            return []
        notices = []
        members = (couple["a"], couple["b"])
        for lvl in range(max(2, old_level + 1), min(20, new_level) + 1):
            spec = COUPLE_LEVEL_REWARDS.get(lvl)
            if spec is None or not self._claim("couple", couple["idx"], lvl):
                continue
            beats, hearts, expressions = spec
            entries = []
            if beats:
                entries.append((mail_mod.BEAT, beats, 1, 1))
            if hearts:
                entries.append((mail_mod.HEARTS, hearts, 1, 1))
            if expressions:
                emo_sn = COUPLE_EMOTION_SNS[(lvl - 2) % len(COUPLE_EMOTION_SNS)]
                entries.append((8, emo_sn, 1, expressions))
            title = f"Nivel de pareja {lvl}".encode("ascii", "ignore")
            text = f"Recompensa por subir al nivel de pareja {lvl}.".encode("ascii", "ignore")
            notices.extend(self._deliver_batch(members, title, text, entries))
        return notices

    def grant_couple_days(self, couple):
        """Premios de Tiempo juntos (1, 22, 100, 200, 300, 365 dias) para ambos miembros."""
        if self.mail is None or couple is None:
            return []
        days = max(0, int((self.clock() - couple["created"]) // 86400))
        notices = []
        members = (couple["a"], couple["b"])
        for milestone, (beats, hearts, powers) in COUPLE_DAY_REWARDS.items():
            if days < milestone or not self._claim("couple_days", couple["idx"], milestone):
                continue
            entries = []
            if beats:
                entries.append((mail_mod.BEAT, beats, 1, 1))
            if hearts:
                entries.append((mail_mod.HEARTS, hearts, 1, 1))
            if powers:
                entries.append((8, SUPER_LOVE_POWER_SN, 1, powers))
            title = f"Aniversario pareja {milestone}d".encode("ascii", "ignore")
            text = f"Premio por cumplir {milestone} dias juntos.".encode("ascii", "ignore")
            notices.extend(self._deliver_batch(members, title, text, entries))
        return notices

    def grant_wedding(self, couple, old_level, new_level):
        """Premios de Categoria de esposos (niveles 2..25) para ambos esposos."""
        if self.mail is None or couple is None or new_level <= old_level:
            return []
        notices = []
        members = (couple["a"], couple["b"])
        for lvl in range(max(2, old_level + 1), min(25, new_level) + 1):
            spec = WEDDING_LEVEL_REWARDS.get(lvl)
            if spec is None or not self._claim("wedding", couple["idx"], lvl):
                continue
            exp, beats, hearts, powers = spec
            entries = []
            if exp:
                entries.append((mail_mod.EXP, exp, 1, 1))
            if beats:
                entries.append((mail_mod.BEAT, beats, 1, 1))
            if hearts:
                entries.append((mail_mod.HEARTS, hearts, 1, 1))
            if powers:
                entries.append((8, SUPER_LOVE_POWER_SN, 1, powers))
            title = f"Nivel de esposos {lvl}".encode("ascii", "ignore")
            text = f"Recompensa por subir al nivel de esposos {lvl}.".encode("ascii", "ignore")
            notices.extend(self._deliver_batch(members, title, text, entries))
        return notices

    def grant_fam(self, fam, accounts, body_form):
        """Premios fisicos de subida de nivel de Fam (11..20) enviados a los integrantes."""
        if self.mail is None or fam is None:
            return []
        lvl = int(fam["level"])
        specs = FAM_LEVEL_REWARDS.get(lvl)
        if not specs or not self._claim("fam", fam["id"], lvl):
            return []
        title = f"Nivel de Fam {lvl}".encode("ascii", "ignore")
        text = f"Recompensa por subir la Fam al nivel {lvl}.".encode("ascii", "ignore")
        notices = []
        for account in accounts:
            form = body_form(account)
            for kind, by_target in specs:
                sn = _resolve_fam_sn(by_target, form)
                if sn is None:
                    continue
                pkt = self.mail.system_mail(account, title, text, kind, sn, duration=4, quantity=1)
                if pkt is not None:
                    notices.append((account, pkt))
        return notices
