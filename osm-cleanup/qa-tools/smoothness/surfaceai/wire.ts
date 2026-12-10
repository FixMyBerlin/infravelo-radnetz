// How a SurfaceAI suggestion changes a task of the list: pure functions, used by `../tasks.ts`.

export type SuggestionLevel = 'high' | 'medium' | 'low'

/** A row of `data/surfaceai.csv` as the task list reads it. */
export type CsvSuggestion = {
  value: string
  confidence: number
  level: SuggestionLevel
  agreeing: number
  counted: number
  bestImage: string | null
}

/** The best image first; it is also the one the options write to `smoothness:mapillary`. */
export function withBestImageFirst(images: string[], bestImage: string | null) {
  if (!bestImage || !images.includes(bestImage)) return images
  return [bestImage, ...images.filter((id) => id !== bestImage)]
}

/** Options with the suggested one first and marked in its label. */
export function withSuggestedOption<T extends { id: string; label: string }>(
  options: T[],
  value: string,
) {
  const suggested = options.find((option) => option.id === value)
  if (!suggested) return options
  return [
    { ...suggested, label: `Vorschlag: ${suggested.label}` },
    ...options.filter((option) => option !== suggested),
  ]
}

/** The sentence of the description, in German; none for a low confidence. */
export function suggestionText(suggestion: CsvSuggestion, valueLabel: string) {
  if (suggestion.level === 'high')
    return `**Vorschlag aus automatischer Bildauswertung:** ${valueLabel} (\`${suggestion.value}\`), ${suggestion.agreeing} von ${suggestion.counted} passenden Bildern zeigen diesen Wert. Der Vorschlag kann falsch sein: Wähle ihn nur, wenn du den Zustand auf dem ersten Bild selbst so siehst.`
  if (suggestion.level === 'medium')
    return `**Hinweis aus automatischer Bildauswertung:** eher ${valueLabel} (\`${suggestion.value}\`), aber unsicher (${suggestion.agreeing} von ${suggestion.counted} passenden Bildern). Entscheide nach den Bildern.`
  return null
}
