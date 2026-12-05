import DownloadIcon from "@mui/icons-material/Download"
import Button from "@mui/material/Button"
import IconButton from "@mui/material/IconButton"
import Tooltip from "@mui/material/Tooltip"
import * as React from "react"

const REPO = "GeneralsZulu/GeneralsOnlineClient"
const RELEASES_PAGE = `https://github.com/${REPO}/releases/latest`
const LATEST_RELEASE_API = `https://api.github.com/repos/${REPO}/releases/latest`

interface ReleaseAsset {
  name: string
  browser_download_url: string
}

// The installer's file name carries the version, so there is no stable
// download URL: look up the latest release's .exe on click. GitHub's API is
// CORS-open and allows 60 unauthenticated calls/hour per visitor IP.
async function latestInstallerUrl(): Promise<string> {
  const res = await fetch(LATEST_RELEASE_API, {
    headers: { Accept: "application/vnd.github+json" },
  })
  if (!res.ok) throw new Error(`GitHub API ${res.status}`)
  const release: { assets?: ReleaseAsset[] } = await res.json()
  const exe = release.assets?.find((a) => a.name.toLowerCase().endsWith(".exe"))
  if (!exe) throw new Error("latest release has no .exe asset")
  return exe.browser_download_url
}

export default function ZuluDownloadButton() {
  const [busy, setBusy] = React.useState(false)

  // A real link to the releases page, so middle-click/copy-link and a failed
  // lookup both land somewhere useful.
  const onClick = async (e: React.MouseEvent<HTMLAnchorElement>) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey) return
    e.preventDefault()
    setBusy(true)
    try {
      window.location.assign(await latestInstallerUrl())
    } catch {
      // Same tab: a window.open after an await is no longer a user gesture,
      // so popup blockers would eat it.
      window.location.assign(RELEASES_PAGE)
    } finally {
      setBusy(false)
    }
  }

  const linkProps = {
    component: "a",
    href: RELEASES_PAGE,
    target: "_blank",
    rel: "noopener",
    onClick,
    disabled: busy,
  } as const

  return (
    <Tooltip title="Download the latest GeneralsOnline Zulu client installer">
      <span>
        <IconButton
          color="inherit"
          aria-label="Download Zulu client"
          {...linkProps}
          sx={{ display: { xs: "inline-flex", md: "none" } }}
        >
          <DownloadIcon />
        </IconButton>
        <Button
          color="inherit"
          startIcon={<DownloadIcon />}
          {...linkProps}
          sx={{ display: { xs: "none", md: "inline-flex" }, mr: 1 }}
        >
          Zulu client
        </Button>
      </span>
    </Tooltip>
  )
}
