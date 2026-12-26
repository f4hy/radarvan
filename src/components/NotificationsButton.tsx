import NotificationsActiveIcon from "@mui/icons-material/NotificationsActive"
import NotificationsNoneIcon from "@mui/icons-material/NotificationsNone"
import Button from "@mui/material/Button"
import Dialog from "@mui/material/Dialog"
import DialogActions from "@mui/material/DialogActions"
import DialogContent from "@mui/material/DialogContent"
import DialogContentText from "@mui/material/DialogContentText"
import DialogTitle from "@mui/material/DialogTitle"
import IconButton from "@mui/material/IconButton"
import Tooltip from "@mui/material/Tooltip"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import * as React from "react"
import { pushConfigApiPushConfigGetOptions } from "../api/@tanstack/react-query.gen"
import {
  type PushState,
  readPushState,
  turnOffPush,
  turnOnPush,
} from "../lib/push"
import { useErrorSnackbar } from "../lib/useErrorSnackbar"
import QueryState from "./QueryState"

const PUSH_STATE_KEY = ["pushState"]

/** The app bar's bell: turns this device's push notifications on and off. */
export default function NotificationsButton() {
  const [open, setOpen] = React.useState(false)
  const { data: state } = useQuery({
    queryKey: PUSH_STATE_KEY,
    queryFn: readPushState,
  })
  const Icon = state === "on" ? NotificationsActiveIcon : NotificationsNoneIcon
  return (
    <>
      <Tooltip title="Notifications">
        <IconButton
          color="inherit"
          aria-label="Notifications"
          onClick={() => setOpen(true)}
        >
          <Icon />
        </IconButton>
      </Tooltip>
      {state && (
        <NotificationsDialog
          state={state}
          open={open}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}

const EXPLANATION: Record<PushState, React.ReactNode> = {
  on: "This device gets a notification when tonight's teams are posted and when it's time to update your map votes.",
  off: "Get a notification on this device when tonight's teams are posted and when it's time to update your map votes. You don't need to log in.",
  blocked:
    "Notifications from Radarvan are blocked. Allow them in your browser's settings for this site, then come back here.",
  "needs-install": (
    <>
      On an iPhone or iPad, add Radarvan to your home screen first:
      <ol>
        <li>
          Tap your browser's Share button (it may be inside the ••• menu).
        </li>
        <li>Choose “Add to Home Screen”.</li>
        <li>Open Radarvan from its new icon and tap the bell again.</li>
      </ol>
    </>
  ),
  unsupported: "This browser can't show notifications.",
}

function NotificationsDialog(props: {
  state: PushState
  open: boolean
  onClose: () => void
}) {
  const { state, open, onClose } = props
  return (
    <Dialog open={open} onClose={onClose} maxWidth="xs" fullWidth>
      <DialogTitle>Notifications</DialogTitle>
      <DialogContent>
        <DialogContentText component="div">
          {EXPLANATION[state]}
        </DialogContentText>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Close</Button>
        {state === "off" && <TurnOnButton />}
        {state === "on" && <TurnOffButton />}
      </DialogActions>
    </Dialog>
  )
}

function useChangePush(change: () => Promise<void>) {
  const queryClient = useQueryClient()
  const { showError, errorSnackbar } = useErrorSnackbar()
  const mutation = useMutation({
    mutationFn: change,
    onError: showError,
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: PUSH_STATE_KEY }),
  })
  return { mutation, errorSnackbar }
}

function TurnOnButton() {
  // Loaded before the tap: asking for permission has to follow it directly.
  const config = useQuery(pushConfigApiPushConfigGetOptions())
  return (
    <QueryState
      query={config}
      what="notification settings"
      loading={<Button disabled>Turn on</Button>}
    >
      {({ public_key }) =>
        public_key ? (
          <SubscribeButton publicKey={public_key} />
        ) : (
          <Button disabled>Not set up yet</Button>
        )
      }
    </QueryState>
  )
}

function SubscribeButton({ publicKey }: { publicKey: string }) {
  const { mutation, errorSnackbar } = useChangePush(() => turnOnPush(publicKey))
  return (
    <>
      <Button
        variant="contained"
        onClick={() => mutation.mutate()}
        disabled={mutation.isPending}
      >
        Turn on
      </Button>
      {errorSnackbar}
    </>
  )
}

function TurnOffButton() {
  const { mutation, errorSnackbar } = useChangePush(turnOffPush)
  return (
    <>
      <Button
        variant="outlined"
        onClick={() => mutation.mutate()}
        disabled={mutation.isPending}
      >
        Turn off
      </Button>
      {errorSnackbar}
    </>
  )
}
