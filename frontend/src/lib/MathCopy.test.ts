import { fireEvent, render, screen } from '@testing-library/svelte'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderMarkdown } from './markdown'
import MathCopy from './MathCopy.svelte'

describe('MathCopy', () => {
  afterEach(() => {
    document.body.innerHTML = ''
    delete (navigator as { clipboard?: unknown }).clipboard
  })

  it('shows a copy button over a formula that copies its LaTeX', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    render(MathCopy)
    const answer = document.createElement('div')
    answer.innerHTML = renderMarkdown('so $\\frac{a}{b}$ and\n\n$$x^2 + 1$$')
    document.body.append(answer)
    expect(screen.queryByLabelText('Copy LaTeX')).toBeNull()

    const [inline, display] = answer.querySelectorAll('.katex')
    await fireEvent.pointerOver(inline.querySelector('.katex-html')!)
    await fireEvent.click(screen.getByLabelText('Copy LaTeX'))
    expect(writeText).toHaveBeenCalledWith('\\frac{a}{b}')
    expect(screen.getByLabelText('Copied')).toBeTruthy()

    await fireEvent.pointerOver(display)
    await fireEvent.click(screen.getByLabelText('Copy LaTeX'))
    expect(writeText).toHaveBeenLastCalledWith('x^2 + 1')
  })

  it('hides the button soon after the pointer leaves the formula', async () => {
    vi.useFakeTimers()
    render(MathCopy)
    const answer = document.createElement('div')
    answer.innerHTML = renderMarkdown('so $y$ holds')
    document.body.append(answer)
    await fireEvent.pointerOver(answer.querySelector('.katex')!)
    expect(screen.getByLabelText('Copy LaTeX')).toBeTruthy()
    await fireEvent.pointerOver(answer.querySelector('p')!)
    await vi.advanceTimersByTimeAsync(300)
    expect(screen.queryByLabelText('Copy LaTeX')).toBeNull()
    vi.useRealTimers()
  })
})
