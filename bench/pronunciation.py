"""
Pronunciation fixes for the German TTS voice.

Piper does not convert text to sound itself: the model config declares
`phoneme_type: espeak`, so espeak-ng turns the text into phonemes first and the
ONNX model only voices what it is handed. Any word espeak-ng gets wrong is
wrong before the voice model ever sees it -- which is why swapping to another
German Piper voice (kerstin, eva_k, ramona, ...) does not help. They all sit
behind the same espeak-ng rules.

espeak-ng's German lexicon covers established loanwords correctly:

    Computer -> kɔmpjˈuːtɜ      Cookie   -> koːkˈiː
    Download -> dˈaʊnləʊd       Team     -> tˈiːm

Proper nouns are the gap. "Minecraft" is not in the lexicon, so the German
letter-to-sound rules apply and produce mˈiːnɛkrˌaft -- "MIE-neh-kraft".

The fix is to spell such words the way a German reader would have to write them
to say them correctly, and to substitute before synthesis. Measured against the
English pronunciation as the target:

    Minecraft  de: mˈiːnɛkrˌaft   ->  Mainkraft  de: mˈaɪŋkraft
                                      Minecraft  en: mˈaɪŋkɹæft

The remaining difference is the German r instead of the English ɹ, which is
what you want inside a German sentence anyway -- the alternative is an audible
accent switch mid-sentence.

Every entry below was verified with EspeakPhonemizer before being added.
Substitutions that did not measurably improve the phonemes were left out rather
than kept on faith; see REJECTED at the bottom for those and why.
"""

import re

import numpy as np

# Spoken form for words espeak-ng's German rules get wrong.
# Left: what Claude writes. Right: what espeak-ng has to read to say it right.
PRONUNCIATION: dict[str, str] = {
    # Games and platforms -- the ones a child is most likely to point at
    "Minecraft": "Mainkraft",
    "Fortnite": "Fortnait",
    "Steam": "Stihm",
    "TikTok": "Tick Tock",
    # Gaming vocabulary
    "Gaming": "Gäming",
    "Gamer": "Gämer",
    "Streamer": "Strihmer",
    "Streaming": "Strihming",
    "Cheat": "Tschiht",
    "Cheats": "Tschihts",
    "Bug": "Bagg",
    "Bugs": "Baggs",
    "Skin": "Skinn",
    "Skins": "Skinns",
    "Crafting": "Kräfting",
    "Upgrade": "Appgrehd",
    # espeak liest "Action" nach den deutschen Buchstabenregeln als
    # aktsjˈoːn -- "Ak-tsi-ohn", wie in "Reaktion". Aufgefallen ist das erst
    # über "Actionthriller": Dort kippte espeak das ganze Wort ins Englische
    # und traf "Action" dadurch zufällig richtig. Sobald "thriller" durch
    # "schriller" ersetzt wird, entfällt der englische Auslöser und der Fehler
    # wird sichtbar. Er war vorher schon da -- "Actionfilm" ist genauso falsch.
    #     Action  aktsjˈoːn  ->  Äkschn  ˈɛkʃn
    # Die -aktion-Wörter sind nicht betroffen: "Reaktion" schreibt sich mit
    # akt-, nicht mit act-.
    "Action": "Äkschn",
    # Buchgattungen -- das Wort steht auf jedem zweiten Buchrücken
    #
    # Der schlimmste Fall in dieser Tabelle: espeak-ng phonemisiert "Thriller"
    # mit den *englischen* Lauten θ und ɹ mitten im deutschen Satz (θɹˈɪlə).
    # Beide gibt es im Deutschen nicht, Thorsten ist ein deutscher Sprecher,
    # und was ein Modell nie gehört hat, kann es nicht sagen.
    #
    # Ziel ist die Duden-Aussprache ˈsrɪlɐ. Über die Schreibung ist sie nicht
    # erreichbar: /sr/ ist im Deutschen kein zulässiger *Wortanlaut*, weshalb
    # espeak jedes anlautende "sr" als Buchstaben buchstabiert ("Sriller" ->
    # ˈɛsrˈɪlɜ, "ßriller" -> ˈɛstsɛtrˈɪlɜ). Wortintern kann espeak die Folge
    # sehr wohl ("Ausrede" -> ˈaʊsrˌeːdə) -- es ist also keine Grenze des
    # Modells, sondern eine der Schreibung.
    #
    # Deshalb wird "Thriller" hier nur auf ein *Trägerwort* abgebildet, und die
    # eigentliche Korrektur passiert eine Ebene tiefer auf den Phonemen; siehe
    # PHONEME_FIXES. "Kriller" ist als Träger gewählt, weil es kein deutsches
    # Wort ist -- seine Lautfolge kann also in keinem echten Satz zufällig
    # vorkommen und versehentlich mitkorrigiert werden. Gemessen über
    # Satzanfang, -mitte, -ende, Komposita, Plural und Großschreibung: immer
    # k r ˈ ɪ l ɜ, ohne Ausnahme.
    "Thriller": "Kriller",
}

# Ersatzschreibungen für den Fall, dass *nicht* über Piper synthetisiert wird
# (server.py fällt auf edge-tts zurück, wenn das Modell nicht lädt). Dort gibt
# es keine Phonemebene, nur Text -- ein Trägerwort käme als solches heraus, und
# "Kriller" vorgelesen zu bekommen wäre schlimmer als ein falsch betontes
# "Thriller". Diese Tabelle ersetzt Trägerwörter deshalb durch die beste
# Schreibung, die für sich allein steht.
_CARRIER_FALLBACK: dict[str, str] = {
    "Kriller": "Schriller",
}

# Wörter, die am *Ende* eines deutschen Kompositums stehen und nur dort falsch
# klingen. Sie brauchen die umgekehrte Regel: kein führendes \b (sonst greift
# nichts), dafür ein Wortende dahinter.
#
#     Psychothriller  sˈaɪkəʊθɹˌɪlə   espeak kippt das ganze Wort ins Englische
#                                      ("SEI-koh-thriller")
#     Barcode         bˈaɾkoːdə       ein Schwa zu viel: "Bar-koh-de"
#
# Warum das Wortende dahinter nötig ist: Ohne diese Bedingung greift die Regel
# auch dort, wo espeak schon richtig liest, und macht es schlechter. Gemessen:
#
#     Decoder   dˈeːkoːdɜ   ->  "Dekohdr"   dˈeːkoːdɾ   -er-Endung verloren
#     Codewort  kˈoːtvɔɾt   ->  "Kohdwort"  kˈoːdvɔɾt   t wird zu d
#
# "Code" allein steht deshalb bewusst *nicht* in der Tabelle oben: kˈoːt ist
# die deutsche Standardaussprache, espeak liefert sie, und es gibt nichts zu
# reparieren. Angestrebt wird auch nicht das englische kˈoʊd -- oʊ fehlt in
# phoneme_id_map, das Modell kann diesen Laut gar nicht bilden.
_COMPOUND_FINAL: dict[str, str] = {
    "Thriller": "Kriller",
    "Code": "Kohd",
}

# Longest first, so "Cheats" is not left as "Tschiht" + "s" by an earlier match
# on "Cheat".
#
# No trailing \b: German compounds these words freely, and espeak gets the
# compound wrong for the same reason it gets the bare word wrong
# ("Minecraftwelt" -> mˈiːnɛkrˌaftvəlt). Matching the prefix fixes the whole
# compound, because the substitution keeps the rest of the word intact
# ("Mainkraftwelt" -> mˈaɪŋkraftvəlt). A leading \b is kept so the match cannot
# start inside another word.
_PATTERN = re.compile(
    r"\b(" + "|".join(sorted(map(re.escape, PRONUNCIATION), key=len, reverse=True)) + r")",
    re.IGNORECASE,
)

# Spiegelbildlich für _COMPOUND_FINAL: ein Buchstabe davor (also nicht am
# Wortanfang -- dort liest espeak schon richtig), das Wortende dahinter, ein
# angehängtes Plural-s erlaubt.
#
#     Barcode   -> greift       Barcodes -> greift
#     Codewort  -> greift nicht (Wortanfang)
#     Decoder   -> greift nicht (Wortende fehlt)
_PATTERN_FINAL = re.compile(
    r"(?<=[^\W\d_])("
    + "|".join(sorted(map(re.escape, _COMPOUND_FINAL), key=len, reverse=True))
    + r")(s?)\b",
    re.IGNORECASE,
)


def _replace(match: "re.Match[str]") -> str:
    """Look the word up case-insensitively; the table is keyed in title case."""
    word = match.group(0)
    for key, value in PRONUNCIATION.items():
        if key.lower() == word.lower():
            return value
    return word


def _replace_final(match: "re.Match[str]") -> str:
    """
    Wie _replace, aber für den Treffer am Kompositumsende.

    Die Ersatzschreibung wird kleingeschrieben: Ein Großbuchstabe im
    Wortinneren ist für espeak eine Wortgrenze, und aus einem Kompositum
    würden zwei Wörter.

        Barcode -> BarKohd  ->  bˈɑːɾ kˈoːt   ("Bar Kohd")
        Barcode -> Barkohd  ->  bˈaɾkoːt      (richtig)
    """
    word, plural = match.group(1), match.group(2)
    for key, value in _COMPOUND_FINAL.items():
        if key.lower() == word.lower():
            return value[0].lower() + value[1:] + plural
    return match.group(0)


def fix_pronunciation(text: str) -> str:
    """
    Rewrite known-mispronounced words into their spoken spelling.

    Only ever applied to the string handed to the synthesizer. The dashboard and
    the analysis log keep the original text -- "Mainkraft" is a phonetic crutch,
    not something anyone should have to read.

    Matches case-insensitively and inside compounds, both of which occur in
    normal German text ("MINECRAFT" on a book cover, "Minecraftwelt" in a
    sentence). The replacement is always the table's spelling, so a shouted
    "MINECRAFT" comes back as "Mainkraft" -- the case is lost, but espeak does
    not pronounce capitals differently anyway.

    Zwei Durchgänge, weil deutsche Komposita das Fremdwort an beiden Enden
    tragen können: erst der Wortanfang ("Thrillerbuch"), dann das Wortende
    ("Psychothriller"). Die Reihenfolge ist unkritisch -- der erste Durchgang
    entfernt die Schreibung, auf die der zweite passt, sodass keine Stelle
    zweimal ersetzt wird.
    """
    if not text:
        return text
    return _PATTERN_FINAL.sub(_replace_final, _PATTERN.sub(_replace, text))


# ---------------------------------------------------------------------------
# Korrektur auf Phonem-Ebene
# ---------------------------------------------------------------------------
#
# Alles oberhalb dieser Linie arbeitet mit Schreibung: Ein Wort wird so
# umgeschrieben, dass espeak-ng zufällig das Richtige daraus macht. Das
# funktioniert, solange die Ziellautung über eine deutsche Schreibung
# überhaupt erreichbar ist -- und genau daran scheitert "Thriller". Die
# Duden-Lautung ˈsrɪlɐ verlangt /sr/ am Wortanfang, was im Deutschen kein
# zulässiger Anlaut ist; espeak buchstabiert dann das S ("Sriller" ->
# ˈɛsrˈɪlɜ). Keine Schreibung kann das umgehen.
#
# Piper synthetisiert aber in drei getrennten, öffentlichen Schritten:
#
#     voice.phonemize(text)          Text   -> Phoneme   (espeak)
#     voice.phonemes_to_ids(phon)    Phoneme -> IDs
#     voice.phoneme_ids_to_audio(id) IDs     -> Audio     (ONNX-Modell)
#
# Zwischen dem ersten und dem zweiten Schritt lässt sich eingreifen. Dort ist
# die Schreibung bereits erledigt und espeaks Anlautregel greift nicht mehr --
# die Laute stehen einfach als Liste da und können getauscht werden.
#
# Geprüft: Alle benötigten Laute (s, r, ɪ, l, ɐ) stehen im phoneme_id_map der
# Stimme, das Modell kann sie also bilden.
#
# Links steht die Lautfolge des Trägerworts aus PRONUNCIATION, rechts die
# Ziellautung.
#
# Betonung und Endsilbe stehen bewusst *nicht* in den Mustern. espeak vergibt
# beides je nach Stellung im Wort neu, und zwar nicht nur kosmetisch:
#
#     Kriller           k r ˈ ɪ l ɜ    allein: Hauptbetonung
#     Krimikriller      k r ˌ ɪ l ɜ    im Kompositum: Nebenbetonung
#     Äkschnkriller     k r   ɪ l ɜ    dort sogar unbetont
#     Psychokriller     s r ˈ ɪ l ɐ    (nach der Ersetzung)
#
# Ein Muster mit fester Betonung greift deshalb nur im ersten Fall -- gemessen,
# nachdem genau das in der Testsuite aufgefallen ist. Ersetzt wird darum nur
# der Anlaut k -> s vor r ɪ l, und die Betonung bleibt, wie espeak sie gesetzt
# hat. Das ɜ der Endsilbe bleibt ebenfalls stehen: Es ist espeaks reguläres
# deutsches -er und im Kompositum richtiger als ein erzwungenes ɐ.
PHONEME_FIXES: list[tuple[list[str], list[str]]] = [
    # "Kriller"  k r … ɪ l   ->   "Thriller"  s r … ɪ l
    (["k", "r"], ["s", "r"]),
]

# Die Ersetzung oben ist absichtlich kurz und würde ohne Absicherung jedes
# "kr" treffen -- "Krimi", "Krokodil", "Kriegsfilm". Sie gilt deshalb nur,
# wenn unmittelbar danach (Betonungszeichen übersprungen) diese Folge steht.
_FIX_CONTEXT: list[str] = ["ɪ", "l"]
_STRESS = ("ˈ", "ˌ")


def _apply_phoneme_fixes(phonemes: list[str]) -> list[str]:
    """
    Ersetzt bekannte Lautfolgen in einer Phonemliste.

    Ein Treffer verlangt zusätzlich zum Muster den Kontext aus _FIX_CONTEXT,
    wobei dazwischenstehende Betonungszeichen übersprungen werden. Sonst
    träfe das kurze Muster "k r" jedes Krimi und jedes Krokodil.

    Nach der Ersetzung wird hinter dem Muster weitergesucht, nicht davor --
    eine ersetzte Stelle kann also nicht erneut Ausgangspunkt eines Treffers
    werden.
    """
    out: list[str] = []
    i = 0
    while i < len(phonemes):
        for quelle, ziel in PHONEME_FIXES:
            if phonemes[i : i + len(quelle)] != quelle:
                continue
            # Kontext prüfen: Betonungszeichen zählen nicht mit.
            j = i + len(quelle)
            rest = [p for p in phonemes[j : j + len(_FIX_CONTEXT) + 2] if p not in _STRESS]
            if rest[: len(_FIX_CONTEXT)] != _FIX_CONTEXT:
                continue
            out.extend(ziel)
            i += len(quelle)
            break
        else:
            out.append(phonemes[i])
            i += 1
    return out


def synthesize_fixed(voice, text: str, syn_config=None):
    """
    Wie voice.synthesize(), aber mit Korrektur auf Phonem-Ebene.

    Gibt dieselben AudioChunk-Objekte zurück, damit die Aufrufstelle in
    server.py unverändert `chunk.audio_int16_bytes` lesen kann.

    Der Text muss bereits durch fix_pronunciation() gelaufen sein -- diese
    Funktion erwartet die Trägerwörter, nicht das Original.

    Fällt auf voice.synthesize() zurück, wenn irgendetwas an der Phonem-Ebene
    nicht wie erwartet aussieht. Eine falsch ausgesprochene Antwort ist ein
    Schönheitsfehler; eine Ausnahme mitten in der Synthese kostet das Kind
    seine Antwort.
    """
    try:
        saetze = voice.phonemize(text)
    except Exception:
        yield from voice.synthesize(text, syn_config=syn_config)
        return

    # Nichts zu tun? Dann den Originalpfad nehmen, statt ihn nachzubauen.
    if not any(
        _apply_phoneme_fixes(list(s)) != list(s) for s in saetze if s
    ):
        yield from voice.synthesize(text, syn_config=syn_config)
        return

    from piper.voice import AudioChunk

    for phonemes in saetze:
        if not phonemes:
            continue
        phonemes = _apply_phoneme_fixes(list(phonemes))
        ids = voice.phonemes_to_ids(phonemes)
        audio = voice.phoneme_ids_to_audio(ids, syn_config)

        # phoneme_ids_to_audio() liefert das rohe Modellausgangssignal --
        # synthesize() wendet danach normalize_audio und volume an. Beides
        # muss hier nachgezogen werden, sonst ist die Lautstärke dieser Sätze
        # eine andere als die der übrigen.
        if syn_config is not None:
            if getattr(syn_config, "normalize_audio", False):
                spitze = float(np.max(np.abs(audio)))
                audio = np.zeros_like(audio) if spitze < 1e-8 else audio / spitze
            if getattr(syn_config, "volume", 1.0) != 1.0:
                audio = audio * syn_config.volume
        audio = np.clip(audio, -1.0, 1.0).astype(np.float32)

        yield AudioChunk(
            sample_rate=voice.config.sample_rate,
            sample_width=2,
            sample_channels=1,
            audio_float_array=audio,
            phonemes=phonemes,
            phoneme_ids=ids,
        )


def fix_carriers_for_text_tts(text: str) -> str:
    """
    Ersetzt Trägerwörter durch lesbare Schreibungen.

    Für den edge-tts-Rückfallpfad in server.py: Dort gibt es keine
    Phonemebene, und "Kriller" würde als solches vorgelesen.
    """
    if not text:
        return text
    return _CARRIER_PATTERN.sub(_replace_carrier, text)


_CARRIER_PATTERN = re.compile(
    r"(" + "|".join(sorted(map(re.escape, _CARRIER_FALLBACK), key=len, reverse=True)) + r")",
    re.IGNORECASE,
)


def _replace_carrier(match: "re.Match[str]") -> str:
    wort = match.group(1)
    for schluessel, wert in _CARRIER_FALLBACK.items():
        if schluessel.lower() == wort.lower():
            return wert
    return match.group(0)



# Checked and deliberately NOT substituted -- espeak-ng already handles these,
# or the substitution measured worse than the original:
#
#   Nintendo   nɪntˈɛndoː     already correct
#   Switch     svˈɪtʃ         only the German v for w, unobtrusive
#   Level      lˈɛvəl         identical to English
#   Computer   kɔmpjˈuːtɜ     in the lexicon
#   Cookie     koːkˈiː        in the lexicon
#   Download   dˈaʊnləʊd      in the lexicon
#   Team       tˈiːm          in the lexicon
#   Update     ˈʌpdeɪt        in the lexicon, exactly the English form --
#                             every substitution tried came out worse
#   Discord    dˈɪskɔɾt       "Disskord" phonemizes identically, no gain
#   Pokemon    pˈoːkeːmˌoːn   German pronunciation is the established one here
#   Roblox     rˈɔblɔks       no spelling tested came closer to ɹˈɑːblɑːks
#   YouTube    jˈuː tˈuːbə    substitutions were worse: espeak reads "Tjuhb"
#                             as spelled-out T-U-B (tˈeːjˈuːp)
#   Code       kˈoːt          allein und am Wortanfang korrekt -- kˈoːt ist die
#                             deutsche Standardaussprache. Falsch ist nur die
#                             Endstellung im Kompositum, siehe _COMPOUND_FINAL.
#                             Das englische kˈoʊd ist nicht erreichbar: oʊ fehlt
#                             in phoneme_id_map.
#
# Für "Thriller" verworfene Ersatzschreibungen -- alle gemessen, drei davon
# angehört:
#
#   Triller        trˈɪlɜ     phonetisch sauber, war kurzzeitig ausgeliefert und
#                             wurde nach dem Anhören verworfen: gebräuchliches
#                             deutsches Substantiv (Vogelgesang), "ein Triller"
#                             ist eine gültige Nominalphrase, das Ohr rastet auf
#                             dem falschen Wort ein.
#   Sriller,       ˈɛsr…      espeak buchstabiert das S, weil /sr/ im Deutschen
#   Csriller,                 kein zulässiger Wortanlaut ist. Betrifft jede
#   Psriller,                 s-anlautende Schreibung -- die deutsche
#   Xriller,                  Aussprache ˈsrɪlɐ ist über die Schreibung
#   Zsriller,                 grundsätzlich nicht erreichbar.
#   Slriller
#   [[srˈIl3]]                IPA-Durchgriff in diesem espeak-Bau nicht aktiv;
#                             die Klammern werden als Buchstaben gelesen
#                             (ˈɛs ˈɛɾ stɹˈɛs ˈiː ˈɛl drˈaɪ).
#   Spannungsroman ʃpˌanʊŋsroːmˈɑːn   klingt einwandfrei, ist aber eine
#                             Übersetzung, keine Aussprache: bei einem Film
#                             schlicht falsch. Diese Tabelle ändert die
#                             Schreibung, nicht die Bedeutung.
