# Touch Screen Spotify Player

Interfaccia a schermo intero per display touch, pensata per controllare Spotify
su Windows. Mostra il brano in riproduzione, la copertina,
l'artista, la posizione e la durata; permette di controllare la riproduzione,
il volume di sistema e di avviare le playlist dell'account Spotify.

## Requisiti

- Windows 10 o 11.
- Python 3.12 consigliato.
- Connessione Internet.
- Account Spotify e app Spotify disponibile su un dispositivo attivo.
- Account Spotify Premium per avviare la riproduzione tramite Spotify Web API.
- Display touch facoltativo: l'interfaccia funziona anche su Desktop.

Dipendenze Python:

- [PyQt6](https://pypi.org/project/PyQt6/) per l'interfaccia.
- [winsdk](https://pypi.org/project/winsdk/) per leggere la sessione multimediale
  di Windows (brano, copertina e stato di riproduzione).
- [soundcard](https://pypi.org/project/SoundCard/) e [NumPy](https://pypi.org/project/numpy/)
  per analizzare l'uscita audio e disegnare il visualizzatore.

## Installazione

In Powershell eseguire:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install PyQt6 winsdk soundcard numpy
```

## Configurazione Spotify

1. Creare un'app nel [Spotify Developer Dashboard](https://developer.spotify.com/dashboard/).
2. Nelle impostazioni dell'app aggiungere il seguente Redirect URI:

   ```text
   http://127.0.0.1:8888/callback
   ```
3. Copiare il **Client ID** dell'app nel file `config.json`

   ```json
   {
     "client_id": "<CLIENT_ID>",
     "icons": {}
   }
   ```

   Se `config.json` esiste già, modifica il Client ID mantenendo le altre
   impostazioni presenti.
4. Al primo avvio si apre il browser per autorizzare
   l'accesso a Spotify; completare il login e tornare all'app.

Il programma usa OAuth con PKCE e richiede i seguenti permessi: lettura delle
playlist private e collaborative, lettura dello stato di riproduzione e
controllo della riproduzione. Il token viene salvato in
`.spotify_token.json`.

## Avvio

Dalla cartella del progetto, con l'ambiente virtuale attivo:

```powershell
python touch_music.py
```

La finestra è senza bordi e sempre in primo piano. Se è collegato uno schermo
1024×600, il programma lo usa; altrimenti apre l'interfaccia sullo schermo
principale.

## Struttura del progetto

Il codice applicativo è organizzato nel package `spotify_player` secondo il
pattern MVC: `models/` gestisce media e Spotify, `views/` contiene finestre,
pagine e widget, `controllers/` coordina i modelli con l'interfaccia. Il file
`touch_music.py` resta il punto d'avvio compatibile.

## Uso

- **Pagina Media:** mostra il brano e la copertina correnti. I pulsanti
  precedente, play/pausa e successivo inviano i comandi multimediali di Windows.
- **Visualizzatore:** le 48 bande reagiscono allo spettro dell'audio in uscita;
  il colore e l'indicatore mostrano l'avanzamento del brano.
- **Volume:** i pulsanti del volume inviano i relativi comandi multimediali di
  Windows.
- **Pagina Playlist:** mostra le playlist Spotify; tocca una playlist per
  avviarla. Il pulsante di aggiornamento ricarica l'elenco.
- **Navigazione:** cambia pagina con uno swipe orizzontale o con i pulsanti in
  basso.
- **Chiusura:** premi `Esc` oppure il pulsante `X`.

Per i controlli multimediali, Spotify deve essere in esecuzione o disponibile
come sessione multimediale di Windows. Se non è possibile avviare la playlist
tramite Web API, il programma prova ad aprirla nell'app Spotify desktop.
Il visualizzatore legge localmente l'uscita audio predefinita di Windows mentre
Spotify risulta in riproduzione. L'audio non viene salvato né inviato; se Spotify
usa un dispositivo di uscita diverso da quello predefinito, il visualizzatore
potrebbe non reagire. Se le dipendenze audio mancano, la barra mostra un avviso
per segnalare che il visualizzatore non è disponibile.

## Icone personalizzate

Si possono sostituire le icone dei pulsanti aggiungendo i percorsi nella sezione
`icons` di `config.json`. Sono supportati percorsi relativi alla cartella del
programma e percorsi assoluti. Per esempio, con le immagini nella cartella
`Icons`:

```json
{
  "client_id": "IL_TUO_CLIENT_ID",
  "icons": {
    "previous": "Icons\\icons8-previous-24.png",
    "play": "Icons\\icons8-play-24.png",
    "pause": "Icons\\icons8-pause-button-24.png",
    "next": "Icons\\icons8-last-24.png",
    "volume_down": "Icons\\icons8-low-volume-24.png",
    "volume_mute": "Icons\\icons8-mute-24.png",
    "volume_up": ""
  }
}
```

Le chiavi disponibili sono `previous`, `play`, `pause`, `next`, `volume_down`,
`volume_mute` e `volume_up`. Lasciare una chiave vuota per usare il simbolo
predefinito. I file mancanti o non validi vengono segnalati nella console e il
pulsante mantiene il simbolo predefinito. Riavviare l'app dopo aver modificato la
configurazione.
