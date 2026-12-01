import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined"
import Tooltip from "@mui/material/Tooltip"

/** A small (i) icon that explains something on hover. */
export function InfoHint(props: { title: string; label: string }) {
  return (
    <Tooltip title={props.title} arrow>
      <InfoOutlinedIcon
        aria-label={props.label}
        sx={{ fontSize: 16, color: "text.secondary", cursor: "help" }}
      />
    </Tooltip>
  )
}
