import { mount, unmount } from 'svelte'
import ConfirmDialog from './ConfirmDialog.svelte'

export type ConfirmOptions = {
  title?: string
  /** Defaults to "Delete" when destructive, else "OK". */
  confirmLabel?: string
  cancelLabel?: string
  /** Red confirm button, for deleting and other steps that can't be undone. */
  destructive?: boolean
}

/** Show the app's own dialog, in place of the browser's: `undefined` cancel label means a notice. */
function show(message: string, props: { title?: string; confirmLabel: string; cancelLabel?: string; destructive?: boolean }) {
  return new Promise<boolean>((resolve) => {
    const dialog = mount(ConfirmDialog, {
      target: document.body,
      props: {
        ...props,
        message,
        onanswer(yes: boolean) {
          void unmount(dialog)
          resolve(yes)
        },
      },
    })
  })
}

/** Ask a yes/no question in the app's own dialog, in place of `confirm()`. Resolves true on yes. */
export function askConfirm(message: string, options: ConfirmOptions = {}): Promise<boolean> {
  const { destructive = false } = options
  return show(message, {
    title: options.title,
    destructive,
    confirmLabel: options.confirmLabel ?? (destructive ? 'Delete' : 'OK'),
    cancelLabel: options.cancelLabel ?? 'Cancel',
  })
}

/** Tell the user something in the app's own dialog, in place of `alert()`. */
export async function showNotice(message: string, title?: string): Promise<void> {
  await show(message, { title, confirmLabel: 'OK' })
}
