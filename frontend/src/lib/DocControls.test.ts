import { fireEvent, render, screen } from '@testing-library/svelte'
import { describe, expect, it, vi } from 'vitest'
import DocControls from './DocControls.svelte'

describe('DocControls', () => {
  it('greys out pages and zoom for a note, with dashes, but keeps the tools', async () => {
    const ontoolchange = vi.fn()
    render(DocControls, { tool: 'select', ontoolchange })
    expect(screen.getByRole('toolbar', { name: 'Note controls' })).toBeInTheDocument()
    expect(screen.getByLabelText('Previous page')).toBeDisabled()
    expect(screen.getByLabelText('Next page')).toBeDisabled()
    expect(screen.getByLabelText('Page number')).toBeDisabled()
    expect(screen.getByLabelText('Page number')).toHaveValue('–')
    expect(screen.getByText('of –')).toBeInTheDocument()
    expect(screen.getByLabelText('Zoom in')).toBeDisabled()
    expect(screen.getByLabelText('Zoom out')).toBeDisabled()
    expect(screen.getByLabelText('Zoom level')).toBeDisabled()
    await fireEvent.click(screen.getByLabelText('Click to ask'))
    expect(ontoolchange).toHaveBeenCalledWith('ask')
  })
})
