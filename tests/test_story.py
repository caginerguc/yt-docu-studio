"""Anlatının akışı (27.12.2026): güçlü final, ara dönüm noktaları, müziğin susması ve kapanıştaki sesli köprü."""

import random
import subprocess
import wave
from types import SimpleNamespace as NS

import numpy as np
from common import TMP, FakeJudge, config, done, load_json, load_plan, ok

from src import agent_researcher as AR, agents_editorial as E, media_generator as M, outro as O, stilbuch, video_renderer as V
from src.plan import PlanAct, PlanSentence


def sent(text, *facts, act=5, evidence="belegt", pause="none"):
    return PlanSentence(id="", act_id=act, text=text, evidence=evidence, fact_ids=list(facts), pause_before=pause)


def arc(finale="F9", turns=("F3", "F5", "F7"), twist="F6"):
    acts = [E.ArcAct(act_id=i, beats=["a"], closing_question="?", fact_ids=f) for i, f in
            enumerate((["F1"], ["F2", "F3"], ["F4", "F5", "F6"], ["F7", "F9"], ["F8"]), 1)]
    for a, t in zip(acts[1:4], turns):
        a.turn_fact_id = t
    return E.ArcPlan(working_title="T", twist_fact_id=twist, acts=acts, finale_fact_id=finale, title_name_fact_id="F1")


FACTS = [NS(id=f"F{i}", status="spekulativ" if i == 8 else "belegt", claim="x") for i in range(1, 10)]

# --- 1. Plan: final olgusu sona saklanır, dönüm noktaları kendi bölümünde kalır
a = arc()
E.place_story_facts(a, FACTS)
ok(a.acts[4].fact_ids == ["F8", "F9"] and "F9" not in a.acts[3].fact_ids, "final olgusu 5. bölümün sonunda, başka bölümde yok")
ok([x.turn_fact_id for x in a.acts] == ["", "F3", "F5", "F7", ""], "2., 3. ve 4. bölümün dönüm noktası")
for bad, why in (("F6", "büyük kırılma"), ("F1", "başlıktaki ad"), ("F8", "belgesiz olgu"), ("F77", "olmayan olgu"), ("", "boş")):
    a = arc(finale=bad)
    E.place_story_facts(a, FACTS)
    ok(a.finale_fact_id == "" and a.acts[4].fact_ids == ["F8"], f"final olamaz, plan bozulmaz: {why}")
a = arc(turns=("F8", "", ""))
a.acts[4].fact_ids = ["F1"]
E.place_story_facts(a, FACTS)
ok(a.acts[1].fact_ids == ["F2", "F3", "F8"], "planda unutulan dönüm olgusu bölümüne eklenir")
a = arc(turns=("F6", "F7", "F9"))
E.place_story_facts(a, FACTS)
ok(not any(x.turn_fact_id for x in a.acts), "kırılma, başka bölümün olgusu ve final ara dönüm noktası sayılmaz")

# --- 2. Zayıf son yakalanır, güçlü son geçer
GOOD = [sent("Unklar bleibt der Verbleib der Akten.", evidence="spekulativ"), sent("Bayern kündigt ein neues Kraftwerk an.", "F8"),
        sent("Es ist auf den Tag genau der 49. Jahrestag des Störfalls.", "F9")]
ok(E.ending_problems(GOOD, "F9") == [], "kısa, belgeli son cümle")
for last, why in ((sent("Was geschah mit dem Wasser?", "F9"), "question"), (sent("So endet dieser Weg.", evidence="ueberleitung"), "no documented"),
                  (sent("Unklar bleibt, wer den Schalter umlegte.", "F9"), "no documented"),
                  (sent("Und der übrige Schrott aus Block A soll nach vielen Jahren dauerhaft im Endlager Schacht Konrad gelagert werden.", "F9"), "words"),
                  (sent("Der Schrott liegt im Endlager.", "F8"), "FINALE fact F9")):
    ok(any(why in p for p in E.ending_problems([*GOOD[:2], last], "F9")), f"zayıf son: {last.text[:45]}")
ok(E.ending_problems([*GOOD[:2], sent("Der Schrott liegt im Endlager.", "F8")]) == [], "final olgusu planlanmadıysa genel kural yeter")
real = load_plan().acts[-1].sentences
ok(E.ending_problems(real), f"Gundremmingen'in sonu bugün geri gönderilirdi: {E.ending_problems(real)}")

# --- 3. Yazar bir kez geri gönderilir; düzelmezse üretim sürer
crew = E.EditorialCrew(FakeJudge([]), "de", FakeJudge([]))
crew.set_story("F6", {"2": "F3", "3": ""}, "F9")
weak = [*GOOD[:2], sent("Was bleibt?", "F8")]
out = lambda s: dict(sentences=[x.model_dump(include={"text", "evidence", "fact_ids", "pause_before"}) for x in s])  # noqa: E731
check = lambda s: E.ending_problems(s, "F9")  # noqa: E731
draft = E.ActDraft(**out(weak))
crew.llm = FakeJudge([out(GOOD)])
got = crew._rewrite_if("P", draft, 20, "act5-end", "THE FINALE", "the ending", check)
ok(check(got.sentences) == [] and "BREAKS THE FINALE" in crew.llm.prompt and "only what the ending needs" in crew.llm.prompt, "zayıf son bir kez geri gönderilir")
crew.llm = FakeJudge([])
ok(crew._rewrite_if("P", draft, 20, "act5-end", "THE FINALE", "the ending", check) is draft, "model yanıt vermezse eldeki metinle sürer")

# --- 4. Kod: duraksamalar, finalden sonraki boş cümle, ekleme ve çıkarma finali bozmaz
acts = [PlanAct(act_id=2, name="b", sentences=[sent("Eins.", "F2", act=2), sent("Zwei.", "F2", act=2), sent("Drei.", "F3", act=2), sent("Vier?", act=2)]),
        PlanAct(act_id=3, name="c", sentences=[sent("Vorher.", "F4", act=3), sent("Der Bruch.", "F6", act=3), sent("Danach.", "F5", act=3)]),
        PlanAct(act_id=5, name="e", sentences=[*(s.model_copy() for s in GOOD), sent("Damit schließt sich der Kreis.", evidence="ueberleitung")])]
E.renumber(acts)
ok(list(crew.ending_issue(acts)) == ["A5-03"] and "fact F9" in crew.ending_issue(acts)["A5-03"], "onarım zayıf sonu görür")
ok(crew.turn_notes(acts) == "", "dönüm noktası bölümün ortasında")
ok(crew.mark_story(acts) and acts[2].sentences[-1].fact_ids == ["F9"], "finalden sonraki olgusuz cümle çıkar")
ok(acts[1].sentences[1].pause_before == "long" and acts[2].sentences[-1].pause_before == "long", "kırılma ve finalden önce uzun duraksama")
crew._insert_after(acts[2], acts[2].sentences[-1], "Neue Tatsache.", "belegt", ["F8"])
ok(acts[2].sentences[-1].fact_ids == ["F9"] and len(acts[2].sentences) == 4, "yeni cümle finalin önüne girer")
ok(E.ending_problems([]) == [] and not crew.mark_story(acts[:1]), "5. bölüm yoksa denetim sessizce geçer")

# Onarım: finalin cümlesi ne çıkarılır ne de olgusu silinir
film = load_plan().acts
E.renumber(film)
held = AR.Dossier.from_dict(load_json("held_plan.json")["dossier"])
end = film[-1].sentences[-1]
end.text, end.fact_ids, end.evidence = "Block C geht am 31. Dezember 2021 vom Netz.", ["F15"], "belegt"
crew.set_story("", {}, "F15")
crit = E.Critique(hook_score=5, pacing_score=5, clarity_score=5, originality_score=5, overall=5, acts_to_rewrite=[], issues=[E.Issue(sentence_id=end.id, problem="p", fix="f")])
fix = lambda action, text, *f: dict(sentence_id=end.id, action=action, text=text, evidence="belegt", fact_ids=list(f))  # noqa: E731
for bad in (fix("rewrite", "Das Betondach des Lagers ist schwächer.", "F14"), fix("cut", "", "F15")):
    crew.llm = FakeJudge([dict(fixes=[bad])])
    crew.repair_sentences(film, held, crit)
    ok(film[-1].sentences[-1].text == "Block C geht am 31. Dezember 2021 vom Netz.", f"onarım finali bozamaz: {bad['action']}")
crew.llm = FakeJudge([dict(fixes=[fix("rewrite", "Zuletzt geht auch Block C vom Netz.", "F15")])])
crew.repair_sentences(film, held, crit)
ok(film[-1].sentences[-1].text == "Zuletzt geht auch Block C vom Netz.", "aynı olguyla daha iyi son cümle alınır")
crew.set_story("", {2: "F9"}, "")
ok("missing" in crew.turn_notes(acts), "eksik dönüm noktası eleştirmene söylenir")
ok("strong documented fact" in stilbuch.rules("de") and "Was wir nicht wissen" in stilbuch.rules("de"), "önce bilinmeyenler, sonda final")


# --- 5. Müzik: kırılmada ve son cümlede susar, ardından başka parça
def timing(act, start, end, pause="none", *facts):
    return V.SentenceTiming(sent("Satz.", *facts, act=act, pause=pause), start - 1, start, end)


def renderer(finale="long", twist="F6", length=150.0):
    r = V.VideoRenderer.__new__(V.VideoRenderer)
    r.plan = NS(twist_fact=twist, seo=NS(music_mood="grave"))
    r.timings = [timing(1, 1, 60), timing(3, 62, 65), timing(3, 70, 76, "none", "F6"), timing(5, 80, 138), timing(5, 142, 147, finale, "F9")]
    r.duration, r.work_dir, r._rng = length, TMP, random.Random(1)
    return r


r = renderer()
ok(r._music_parts() == [(0.0, 70), (76 + V.TURN_BACK_S, 142)], f"müzik aralıkları: {r._music_parts()}")
ok(renderer(finale="none")._music_parts()[-1][1] == 149.0, "zayıf sonda eski yavaş sönüş")
ok(len(renderer(twist="F0")._music_parts()) == 1, "kırılma bulunamazsa müzik değişmez")
config.MUSIC_TURN = False
ok(r._music_parts() == [(0.0, 149.0)], "tek ayarla kapanır")
config.MUSIC_TURN = True
r2 = renderer()
r2.timings.append(V.SentenceTiming(PlanSentence(id="", act_id=5, text="Satz.", evidence="ueberleitung", pause_before="long", aphorism=True), 147, 148, 149))
ok(r2._finale() is r2.timings[-2] and r2._music_parts() == r._music_parts(), "aforizma varsa müzik finalle susar, bir daha başlamaz")
for good in ("Eine Strafe lässt sich erlassen. Verlorene Jahre nicht.", "Manche Wahrheit kommt an, wenn niemand mehr wartet."):
    ok(stilbuch.aphorism_problems(good) == [], f"kullanılabilir: {good}")
for bad in ("Die Zeit heilt alle Wunden.", "Daraus sollten alle lernen.", "Und was bleibt?", "28 Jahre sind lang.", "„Alles fließt“, sagte er.",
            "Du kannst es nicht ändern.", "Schweigen.", "Unklar bleibt, wer die Schuld trägt.", " ".join(["Wort"] * 13) + "."):
    ok(stilbuch.aphorism_problems(bad), f"elenir ({', '.join(stilbuch.aphorism_problems(bad))}): {bad[:45]}")
voice = TMP / "narration.wav"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "150", str(voice)], check=True)
mix = r.mix_audio(voice)
ok(len(r.music_used) >= 2 and len(set(r.music_used)) == len(r.music_used), f"kırılmadan sonra başka parça: {r.music_used}")


def level(path, t, d=1.0):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-t", str(d), "-i", str(path), "-ac", "1", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    v = np.frombuffer(raw, np.float32)
    return 20 * np.log10(np.sqrt(np.mean(v**2)) + 1e-9)


long_mix = renderer(length=1500.0)
long_mix.timings[-1] = timing(5, 1492, 1497, "long", "F9")
ok(len(long_mix.pick_music(1400)) >= 3 and long_mix._music_parts()[1][1] == 1492, "uzun videoda birkaç parça art arda")

loud, quiet = [level(mix, t, 3) for t in (30, 110)], [level(mix, t) for t in (71, 74, 143, 146, 148.5)]
ok(min(loud) > max(quiet) + 25, f"müzik çalarken {[round(x) for x in loud]} dB, susunca {[round(x) for x in quiet]} dB")
ok(abs(V.probe_duration(mix) - 150) < 0.2, "ses süresi değişmez")
tones = []
for hz in (220, 330, 440, 550):
    tones.append(TMP / f"ton{hz}.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=f={hz}:d=40:r=48000", str(tones[-1])], check=True)
r.pick_music = lambda need, avoid=(): [t for t in tones if t not in avoid][:2]
mix = r.mix_audio(voice)
ok(r.music_used == [t.name for t in tones] and level(mix, 74) < -60 < level(mix, 38) and level(mix, 100) > -40 and level(mix, 146) < -60,
   "her bölümde birkaç parça: geçişler çalışır, sessizlik yerinde")
ok(V.VideoRenderer.length_padding(480, 4, 20.0 - (V.OUTRO_S - V.FINALE_TAIL_S))[0] > V.VideoRenderer.length_padding(480, 4, 20.0)[0], "kısa son boşluk 8:30 hesabına katılır")

# Anlatım gerçek ses dosyalarıyla birleşir: güçlü sonda kısa, zayıf sonda eski boşluk
config.AUDIO_DIR = TMP / "audio"
config.AUDIO_DIR.mkdir(exist_ok=True)


def narrate(pause):
    b = V.VideoRenderer.__new__(V.VideoRenderer)
    sents = [sent("Eins.", "F1", act=1), sent("Zwei.", "F8"), sent("Drei.", "F9", pause=pause)]
    b.plan, b.work_dir = NS(acts=[PlanAct(act_id=1, name="a", sentences=sents[:1]), PlanAct(act_id=5, name="e", sentences=sents[1:])]), TMP
    E.renumber(b.plan.acts)
    for x in sents:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=1", str(config.AUDIO_DIR / f"{x.id}.mp3")], check=True)
    path = b.build_narration()
    return b.tail_s, V.probe_duration(path) - b.duration


ok(narrate("long")[0] == V.FINALE_TAIL_S and narrate("none")[0] == V.OUTRO_S and abs(narrate("long")[1]) < 0.05, "son söz ile kapanış arasındaki boşluk")

# --- 6. Kapanışta sesli köprü
for line in config.OUTRO_LINES["de"]:
    ok(not stilbuch.addresses_viewer(line) and len(line.split()) <= 12, f"hitapsız ve kısa: {line}")
g = M.MediaGenerator.__new__(M.MediaGenerator)
g.plan, g.lang, spoken = NS(case_no=21), config.get_lang("de"), []
g._google_tts_one = lambda sid, text, cfg: spoken.append((sid, text))
g._outro_line(google=True)
ok(spoken == [("outro_line", config.OUTRO_LINES["de"][1])], "cümle anlatıcının sesiyle istenir, sırayla değişir")


def broken(*_):
    raise M.GoogleTTSError("503")


g._google_tts_one = broken
g._outro_line(google=True)
ok(True, "ses üretilemezse üretim durmaz")
for google in (True, False):                 # iki ses yolunda da cümle anlatımla aynı sesten gelir
    config.GOOGLE_TTS_API_KEY, calls = "x" if google else "", []
    g.plan = NS(case_no=0, sentences=lambda: [NS(id="A1-00", text="Eins."), NS(id="A1-01", text="Zwei.")])
    g._google_tts_one = lambda sid, text, cfg, calls=calls: calls.append(("google", sid))

    async def edge(sem, sid, text, calls=calls):
        calls.append(("edge", sid))

    g._tts_one = edge
    g.generate_narration()
    ok(calls[-1] == ("google" if google else "edge", "outro_line") and len({c[0] for c in calls}) == 1 and len(calls) == 3, f"tek ses: {calls}")
config.OUTRO_VOICE, calls[:] = False, []
g.generate_narration()
ok(len(calls) == 2, "OUTRO_VOICE=0: kapanış konuşmasız")
config.OUTRO_VOICE = True
line = TMP / "outro_line.mp3"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=2.4", str(line)], check=True)


def outro_wav(voice_file):
    p = TMP / "outro.wav"
    O.rng = np.random.default_rng(7)
    O.make_audio(str(p), voice=voice_file)
    with wave.open(str(p)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


plain, said = outro_wav(None), outro_wav(line)
rms = lambda x, a, b: float(np.sqrt(np.mean(x[int(a * 48000) : int(b * 48000)] ** 2)))  # noqa: E731
ok(rms(said, O.VOICE_T, O.VOICE_T + 2) > 3 * rms(plain, O.VOICE_T, O.VOICE_T + 2), "cümle duyulur, uğultunun belirgin üstünde")
ok(np.allclose(plain[: int(O.VOICE_T * 48000) - 100][:80000], said[: int(O.VOICE_T * 48000) - 100][:80000]) and len(plain) == len(said), "süre ve öncesi aynı")
ok(np.abs(said).max() < 1 and O.STAMP_T < O.VOICE_T < 5, "patlama yok, damgadan sonra")
(TMP / "bozuk.mp3").write_bytes(b"x" * 3000)
ok(O.read_voice(TMP / "bozuk.mp3") is None and O.read_voice(TMP / "yok.mp3") is None, "bozuk ya da eksik ses: kapanış konuşmasız")
done()
