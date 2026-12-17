// The six places where sett was ground, with their OSM ways and what the sources say (see README.md).
// The texts are German on purpose: the mappers read them in the tasks.

export type PlaceWay = {
  id: number
  /** Overrides of the place; with several years each gets its own answer, the proposed one first */
  years?: number[]
  yearText?: string
  doneFrom?: string
  /** Day from which older photos are offered for comparison, and the line above them */
  beforeFrom?: string
  beforeText?: string
  /** Why this way may not be ground, or not over its whole length */
  doubt?: string
  /** A source that names this very way or piece */
  ownSource?: string
}

export type Place = {
  name: string
  bezirk: string
  section: string
  years: number[]
  yearText: string
  /** First day on which photos show the finished surface */
  doneFrom: string
  infravelo: string
  infraveloScope: string
  sources: { label: string; url: string; text: string }[]
  ways: PlaceWay[]
}

const priesterwegOwnSource =
  'Der Weg verweist in seinem `note` auf den OSM-Hinweis 4659483. Der Hinweis selbst beschreibt nur den Abschnitt.'
const priesterwegLoop =
  'Der Weg gehört zur Schleife am Bahnhof, nicht zur durchgehenden Fahrbahn. Ob die Schleife mit geschliffen wurde, sagt keine Quelle.'

const hufelandLate = {
  years: [2026, 2025],
  yearText:
    'Offen, vorgeschlagen ist 2026. Der größte Teil der Straße wurde im Oktober und November 2025 geschliffen, die fehlenden Stücke bis August 2026. In OSM galt dieser Weg bis August 2026 als rau. Zeigen die Fotos vom November 2025 schon den ganzen Weg geschliffen, wähle 2025.',
  doneFrom: '2026-08-15',
  beforeFrom: '2025-11-02',
  beforeText: 'Zwischen den beiden Bauphasen (ab 02.11.2025), zeigen das richtige Jahr:',
} satisfies Partial<PlaceWay>

const planuferBetween =
  'Der OSM-Hinweis 5562180 nennt die beiden letzten Wege im Osten einzeln. Dieser Weg liegt im beschriebenen Abschnitt, wird aber nicht einzeln genannt.'

export const places: Place[] = [
  {
    name: 'Priesterweg',
    bezirk: 'Tempelhof-Schöneberg',
    section:
      'Priesterweg am Hans-Baluschek-Park, rund 250 m (261 m laut Steckbrief) in Richtung Prellerweg.',
    years: [2025],
    yearText: '2025. Die Arbeiten waren im März 2025.',
    doneFrom: '2025-04-01',
    infravelo: 'https://www.infravelo.de/projekt/pilotprojekt-priesterweg-hans-baluschek-park/',
    infraveloScope: 'beschreibt den Abschnitt als Ganzes, ohne genaue Enden.',
    sources: [
      {
        label: 'OSM-Hinweis 4659483',
        url: 'https://www.openstreetmap.org/note/4659483',
        text: 'bestätigt das Schleifen vor Ort und begründet `smoothness=intermediate`. An einigen Stellen hat das Schleifen laut Hinweis nicht gut funktioniert.',
      },
    ],
    ways: [
      { id: 102486250, ownSource: priesterwegOwnSource },
      { id: 1485295572, ownSource: priesterwegOwnSource },
      { id: 1100615949, ownSource: priesterwegOwnSource },
      { id: 820372767, ownSource: priesterwegOwnSource },
      {
        id: 1100616322,
        ownSource: priesterwegOwnSource,
        doubt:
          'Der OSM-Hinweis setzt den Anfang ungefähr an das südliche Ende dieses Wegs. Prüfe, ob auch dieses Stück geschliffen ist.',
      },
      {
        id: 1485295573,
        ownSource: priesterwegOwnSource,
        doubt:
          'Das ist das nördliche Ende. Der OSM-Hinweis setzt den Anfang etwas weiter südlich, gleich danach kommt raues Pflaster.',
      },
      { id: 102486201, ownSource: priesterwegOwnSource, doubt: priesterwegLoop },
      { id: 1155245760, ownSource: priesterwegOwnSource, doubt: priesterwegLoop },
      { id: 22114610, ownSource: priesterwegOwnSource, doubt: priesterwegLoop },
      { id: 1155392799, ownSource: priesterwegOwnSource, doubt: priesterwegLoop },
    ],
  },
  {
    name: 'Corinthstraße',
    bezirk: 'Friedrichshain-Kreuzberg',
    section:
      'Corinthstraße zwischen Markgrafendamm und Bödikerstraße, 144 m. Geschliffen wurde nur die Fahrbahn, nicht die Flächen, auf denen Autos parken.',
    years: [2025],
    yearText: '2025. Die Arbeiten waren im November 2025.',
    doneFrom: '2025-11-16',
    infravelo: 'https://www.infravelo.de/projekt/corinthstrasse/',
    infraveloScope: 'nennt den Abschnitt zwischen den beiden Querstraßen.',
    sources: [],
    ways: [
      {
        id: 24021390,
        doubt:
          'Der Weg ist länger als die 144 m der Projektseite. Wahrscheinlich sind die Enden an den Kreuzungen nicht geschliffen.',
        ownSource:
          'Die Projektseite nennt genau die Strecke dieses Wegs, von Querstraße zu Querstraße.',
      },
    ],
  },
  {
    name: 'Hufelandstraße',
    bezirk: 'Pankow',
    section:
      'Hufelandstraße zwischen Greifswalder Straße und Am Friedrichshain, 622 m. Geschliffen wurden die Fahrgasse und die Querungen, nicht die Parkflächen.',
    years: [2025],
    yearText:
      '2025. Der größte Teil der Straße wurde im Oktober und November 2025 geschliffen. Die Markierungen kamen erst 2026.',
    doneFrom: '2025-11-02',
    infravelo: 'https://www.infravelo.de/projekt/hufelandstrasse/',
    infraveloScope:
      'gilt für die ganze Straße. Als Bauzeit steht dort Ende 2025 bis Ende 2026, mit Markierung und Schildern.',
    sources: [
      {
        label: 'OSM-Hinweis 5010352',
        url: 'https://www.openstreetmap.org/note/5010352',
        text: 'beschreibt, wann welches Stück geschliffen war.',
      },
    ],
    ways: [
      { id: 1411626292 },
      { id: 1133993574, ...hufelandLate, doubt: 'Das Jahr ist offen.' },
      { id: 1411626291 },
      { id: 1133993575, ...hufelandLate, doubt: 'Das Jahr ist offen.' },
      {
        id: 1411626283,
        ...hufelandLate,
        yearText:
          '2026 für den Weg als Ganzes: Das Stück an den Hausnummern 20 bis 24 blieb wegen einer Baustelle bis zum Sommer 2026 rau, der Rest war schon im November 2025 geschliffen. Willst du es genau eintragen, teile den Weg und gib den früher geschliffenen Teilen 2025.',
        doubt: 'Der Weg wurde in zwei Jahren geschliffen.',
        ownSource:
          'Der OSM-Hinweis 5010352 nennt das Stück an den Hausnummern 20 bis 24, das auf diesem Weg liegt.',
      },
      { id: 4615063 },
      { id: 1411626281, ...hufelandLate, doubt: 'Das Jahr ist offen.' },
      { id: 1411626282 },
      { id: 69755075 },
    ],
  },
  {
    name: 'Herrfurthplatz Nord',
    bezirk: 'Neukölln',
    section: 'Nordseite des Herrfurthplatzes, 152 m. Die Südseite wurde nicht geschliffen.',
    years: [2026],
    yearText: '2026. Die Arbeiten waren im ersten Halbjahr 2026.',
    doneFrom: '2026-06-09',
    infravelo: 'https://www.infravelo.de/projekt/herrfurthplatz/',
    infraveloScope: 'gilt für den Platz als Ganzes und nennt die Nordseite nicht ausdrücklich.',
    sources: [
      {
        label: 'OSM-Hinweis 5467477',
        url: 'https://www.openstreetmap.org/note/5467477',
        text: 'bestätigt vor Ort, dass die Nordseite geschliffen ist.',
      },
    ],
    ways: [
      { id: 901251938 },
      { id: 901251940 },
      { id: 901251941 },
      { id: 889203671 },
      { id: 901251943 },
      { id: 901251946 },
      { id: 155605301 },
      {
        id: 400740373,
        doubt:
          'Das kurze Stück heißt Herrfurthstraße und liegt östlich vom Platz. Die anderen sieben Wege ergeben allein schon die 152 m der Projektseite. Wahrscheinlich gehört es nicht dazu.',
      },
    ],
  },
  {
    name: 'Grünauer Weg',
    bezirk: 'Treptow-Köpenick',
    section:
      'Grünauer Weg in Schmöckwitz bis zur Landesgrenze, rund 350 m lang und 3 m breit. Nur die gepflasterte Hälfte der Fahrbahn wurde geschliffen, die andere Hälfte ist unbefestigt. Deshalb musst du den Weg nicht teilen.',
    years: [2026],
    yearText:
      '2026. Geplant waren die Arbeiten für September 2026, Ende Oktober war das Pflaster geschliffen.',
    doneFrom: '2026-10-01',
    infravelo: 'https://www.infravelo.de/projekt/gruenauer-weg/',
    infraveloScope: 'beschreibt den Abschnitt als Ganzes, ohne genaue Enden.',
    sources: [
      {
        label: 'OSM-Hinweis 5475630',
        url: 'https://www.openstreetmap.org/note/5475630',
        text: 'bestätigt vor Ort, dass das Pflaster geschliffen ist, und schlägt `smoothness=good` vor. In OSM steht ein anderer oder kein Wert.',
      },
    ],
    ways: [
      { id: 1005005487 },
      { id: 260757211 },
      {
        id: 910870232,
        doubt:
          'Das sind die letzten Meter an der Kreuzung. Es ist offen, ob bis hierher geschliffen wurde.',
      },
    ],
  },
  {
    name: 'Planufer',
    bezirk: 'Friedrichshain-Kreuzberg',
    section:
      'Planufer von der Dieffenbachstraße bis kurz hinter die Admiralbrücke, 295 m. Die Brücke selbst wurde nicht geschliffen.',
    years: [2026],
    yearText:
      '2026. Die Arbeiten begannen Mitte November 2026, am 11. Dezember 2026 war das Pflaster geschliffen.',
    doneFrom: '2026-12-11',
    infravelo: 'https://www.infravelo.de/projekt/projekt-planufer/',
    infraveloScope: 'gilt für den Abschnitt als Ganzes, ohne genaue Enden.',
    sources: [
      {
        label: 'OSM-Hinweis 5562180',
        url: 'https://www.openstreetmap.org/note/5562180',
        text: 'bestätigt das Schleifen vor Ort und beschreibt das östliche Ende.',
      },
    ],
    ways: [
      { id: 840875318, ownSource: planuferBetween },
      { id: 1323817860, ownSource: planuferBetween },
      { id: 1323817861, ownSource: planuferBetween },
      { id: 1323873706, ownSource: planuferBetween },
      { id: 1316162415, ownSource: planuferBetween },
      { id: 840875319, ownSource: planuferBetween },
      { id: 683513744, ownSource: 'Der OSM-Hinweis 5562180 nennt genau diesen Weg.' },
      {
        id: 1323817859,
        ownSource:
          'Der OSM-Hinweis 5562180 nennt genau diesen Weg als letztes geschliffenes Stück.',
      },
    ],
  },
]
