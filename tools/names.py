"""Writes locale/<lang>/names.json – the entity names Home Assistant shows, in every language."""
import json
from pathlib import Path

K = ["temperature", "memory", "free_space", "wifi_signal", "uptime", "state", "state.idle", "state.listening",
     "state.thinking", "state.speaking", "state.sleeping", "heard", "said", "microphone_off", "volume", "sleeping",
     "listen", "stop", "say", "ask", "restart_ovos", "restart", "shutdown"]
T = {
 "en-us": ["Temperature", "Memory in use", "Free space", "Wi-Fi signal", "Up for", "State", "Idle", "Listening",
           "Thinking", "Speaking", "Asleep", "Last heard", "Last said", "Microphone off", "Volume", "Asleep",
           "Listen", "Stop", "Say", "Ask", "Restart OpenVoiceOS", "Restart", "Shut down"],
 "da-dk": ["Temperatur", "Hukommelse i brug", "Ledig plads", "Wi-Fi-signal", "Oppe i", "Tilstand", "Venter", "Lytter",
           "Tænker", "Taler", "Sover", "Sidst hørt", "Sidst sagt", "Mikrofon fra", "Lydstyrke", "Sover",
           "Lyt", "Stop", "Sig", "Spørg", "Genstart OpenVoiceOS", "Genstart", "Sluk"],
 "de-de": ["Temperatur", "Belegter Speicher", "Freier Platz", "WLAN-Signal", "Läuft seit", "Zustand", "Bereit", "Hört zu",
           "Denkt nach", "Spricht", "Schläft", "Zuletzt gehört", "Zuletzt gesagt", "Mikrofon aus", "Lautstärke", "Schläft",
           "Zuhören", "Stopp", "Sagen", "Fragen", "OpenVoiceOS neu starten", "Neu starten", "Herunterfahren"],
 "sv-se": ["Temperatur", "Minne som används", "Ledigt utrymme", "Wi-Fi-signal", "Igång i", "Läge", "Väntar", "Lyssnar",
           "Tänker", "Pratar", "Sover", "Senast hört", "Senast sagt", "Mikrofon av", "Volym", "Sover",
           "Lyssna", "Stoppa", "Säg", "Fråga", "Starta om OpenVoiceOS", "Starta om", "Stäng av"],
 "nb-no": ["Temperatur", "Minne i bruk", "Ledig plass", "Wi-Fi-signal", "Oppe i", "Tilstand", "Venter", "Lytter",
           "Tenker", "Snakker", "Sover", "Sist hørt", "Sist sagt", "Mikrofon av", "Volum", "Sover",
           "Lytt", "Stopp", "Si", "Spør", "Start OpenVoiceOS på nytt", "Start på nytt", "Slå av"],
 "nl-nl": ["Temperatuur", "Geheugen in gebruik", "Vrije ruimte", "Wifi-signaal", "Aan sinds", "Status", "Wacht", "Luistert",
           "Denkt na", "Spreekt", "Slaapt", "Laatst gehoord", "Laatst gezegd", "Microfoon uit", "Volume", "Slaapt",
           "Luisteren", "Stoppen", "Zeggen", "Vragen", "OpenVoiceOS herstarten", "Herstarten", "Uitschakelen"],
 "fr-fr": ["Température", "Mémoire utilisée", "Espace libre", "Signal Wi-Fi", "Allumé depuis", "État", "En attente", "Écoute",
           "Réfléchit", "Parle", "Endormi", "Dernière écoute", "Dernière parole", "Micro coupé", "Volume", "Endormi",
           "Écouter", "Arrêter", "Dire", "Demander", "Redémarrer OpenVoiceOS", "Redémarrer", "Éteindre"],
 "es-es": ["Temperatura", "Memoria en uso", "Espacio libre", "Señal wifi", "Encendido desde hace", "Estado", "En espera", "Escuchando",
           "Pensando", "Hablando", "Dormido", "Lo último oído", "Lo último dicho", "Micrófono apagado", "Volumen", "Dormido",
           "Escuchar", "Parar", "Decir", "Preguntar", "Reiniciar OpenVoiceOS", "Reiniciar", "Apagar"],
 "it-it": ["Temperatura", "Memoria in uso", "Spazio libero", "Segnale Wi-Fi", "Acceso da", "Stato", "In attesa", "Ascolta",
           "Pensa", "Parla", "Dorme", "Ultima cosa sentita", "Ultima cosa detta", "Microfono spento", "Volume", "Dorme",
           "Ascolta", "Ferma", "Di'", "Chiedi", "Riavvia OpenVoiceOS", "Riavvia", "Spegni"],
 "pt-pt": ["Temperatura", "Memória em uso", "Espaço livre", "Sinal Wi-Fi", "Ligado há", "Estado", "À espera", "A ouvir",
           "A pensar", "A falar", "A dormir", "Último ouvido", "Último dito", "Microfone desligado", "Volume", "A dormir",
           "Ouvir", "Parar", "Dizer", "Perguntar", "Reiniciar o OpenVoiceOS", "Reiniciar", "Desligar"],
 "pt-br": ["Temperatura", "Memória em uso", "Espaço livre", "Sinal Wi-Fi", "Ligado há", "Estado", "Aguardando", "Ouvindo",
           "Pensando", "Falando", "Dormindo", "Último ouvido", "Último dito", "Microfone desligado", "Volume", "Dormindo",
           "Ouvir", "Parar", "Dizer", "Perguntar", "Reiniciar o OpenVoiceOS", "Reiniciar", "Desligar"],
 "ca-es": ["Temperatura", "Memòria en ús", "Espai lliure", "Senyal wifi", "Engegat des de fa", "Estat", "En espera", "Escoltant",
           "Pensant", "Parlant", "Adormit", "L'últim que ha sentit", "L'últim que ha dit", "Micròfon apagat", "Volum", "Adormit",
           "Escolta", "Atura", "Digues", "Pregunta", "Reinicia l'OpenVoiceOS", "Reinicia", "Apaga"],
 "gl-es": ["Temperatura", "Memoria en uso", "Espazo libre", "Sinal wifi", "Acendido desde hai", "Estado", "Agardando", "Escoitando",
           "Pensando", "Falando", "Durmindo", "O último oído", "O último dito", "Micrófono apagado", "Volume", "Durmindo",
           "Escoitar", "Parar", "Dicir", "Preguntar", "Reiniciar OpenVoiceOS", "Reiniciar", "Apagar"],
 "eu-es": ["Tenperatura", "Erabilitako memoria", "Leku librea", "Wifi seinalea", "Piztuta", "Egoera", "Zain", "Entzuten",
           "Pentsatzen", "Hitz egiten", "Lotan", "Entzundako azkena", "Esandako azkena", "Mikrofonoa itzalita", "Bolumena", "Lotan",
           "Entzun", "Gelditu", "Esan", "Galdetu", "Berrabiarazi OpenVoiceOS", "Berrabiarazi", "Itzali"],
}
here = Path(__file__).resolve().parent.parent / "ovos_phal_plugin_esphome" / "locale"
for code, vals in T.items():
    (here / code).mkdir(parents=True, exist_ok=True)
    (here / code / "names.json").write_text(json.dumps(dict(zip(K, vals, strict=True)), ensure_ascii=False, indent=1) + "\n",
                                            encoding="utf-8")
print(len(T), "languages")
