import { fireEvent, screen } from '@testing-library/svelte'
import { describe, expect, it } from 'vitest'
import { askConfirm, showNotice } from './ask'

describe('askConfirm', () => {
  it('focuses the confirm button, and Enter says yes', async () => {
    const answer = askConfirm('Gone for good.', { title: 'Delete this?', destructive: true })
    const dialog = await screen.findByRole('alertdialog', { name: 'Delete this?' })
    expect(dialog).toHaveAccessibleDescription('Gone for good.')
    expect(screen.getByRole('button', { name: 'Delete' })).toHaveFocus()
    await fireEvent.keyDown(dialog, { key: 'Enter' })
    expect(await answer).toBe(true)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })

  it('cancels on Escape, Cancel or the backdrop', async () => {
    let answer = askConfirm('Sure?')
    await fireEvent.keyDown(await screen.findByRole('alertdialog'), { key: 'Escape' })
    expect(await answer).toBe(false)

    answer = askConfirm('Sure?')
    await fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }))
    expect(await answer).toBe(false)

    answer = askConfirm('Sure?')
    const backdrop = (await screen.findByRole('alertdialog')).parentElement!
    await fireEvent.pointerDown(backdrop)
    expect(await answer).toBe(false)
  })

  it('keeps keys from reaching the page underneath', async () => {
    let reached = false
    const listen = () => (reached = true)
    window.addEventListener('keydown', listen)
    const answer = askConfirm('Sure?')
    await fireEvent.keyDown(await screen.findByRole('alertdialog'), { key: 'c' })
    await fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' })
    window.removeEventListener('keydown', listen)
    await answer
    expect(reached).toBe(false)
  })
})

describe('showNotice', () => {
  it('shows a message with only OK', async () => {
    const shown = showNotice('Could not download the note.')
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('Could not download the note.')
    expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()
    await fireEvent.click(screen.getByRole('button', { name: 'OK' }))
    await shown
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
