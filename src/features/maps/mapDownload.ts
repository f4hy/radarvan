// Map search + download helpers over the generated client.

import {
  getMapDownloadApiMapDownloadMapNameGet,
  getMapsByPlayerCountApiMapsByPlayerCountGet,
} from "../../api/sdk.gen"

export type MapOption = { name: string; playerCount: number }

// Every map with stored geometry, which are the ones with a `.map` file to
// download. Deduplicated, in case a map is in two player-count groups.
export async function fetchMapOptions(): Promise<MapOption[]> {
  const { data: groups } = await getMapsByPlayerCountApiMapsByPlayerCountGet()
  const byName = new Map<string, number>()
  for (const group of groups) {
    for (const name of group.maps) {
      byName.set(name, group.playerCount)
    }
  }
  return [...byName.entries()]
    .map(([name, playerCount]) => ({ name, playerCount }))
    .sort((a, b) => a.name.localeCompare(b.name))
}

function downloadURI(uri: string, name: string) {
  const link = document.createElement("a")
  link.download = name
  link.href = uri
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
}

// Fetches a presigned URL for the map's zip (a bare `.map` for maps saved without
// one) and triggers the browser download. The save name is signed into the URL's
// Content-Disposition - `download` alone is ignored on a cross-origin (S3)
// href, same as the replay download in MatchCard.
export async function downloadMapFile(mapName: string): Promise<void> {
  const { data: result } = await getMapDownloadApiMapDownloadMapNameGet({
    path: { map_name: mapName },
  })

  downloadURI(result.url, result.filename)
}
