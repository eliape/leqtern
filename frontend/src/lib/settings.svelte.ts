// The settings that go with the reader rather than with this browser: kept in the saved workspace
// (see Workspace.snapshot), so they are the same in every browser and in the Mac app later. Each
// is also remembered in this browser, so the app starts with it before the workspace has loaded.
// Instructions and "About you" live on the workspace itself; the quiz settings are in quizMask.

import { savedZoomFollowsChat, saveZoomFollowsChat } from './chatZoom'
import { type EffortId, EFFORTS, knownModel, type ModelId, savedEffort, saveEffort, savedModel, saveModel } from './models'
import { applyTheme, savedTheme, type Theme, THEMES } from './theme'

export const settings = $state({
  theme: savedTheme(),
  model: savedModel() as ModelId,
  effort: savedEffort() as EffortId,
  zoomFollowsChat: savedZoomFollowsChat(),
})

export function setTheme(theme: Theme) {
  settings.theme = theme
  applyTheme(theme)
}

export function setModel(model: ModelId) {
  settings.model = model
  saveModel(model)
}

export function setEffort(effort: EffortId) {
  settings.effort = effort
  saveEffort(effort)
}

export function setZoomFollowsChat(on: boolean) {
  settings.zoomFollowsChat = on
  saveZoomFollowsChat(on)
}

/** Settings as saved in the workspace file. */
export type SavedSettings = {
  theme?: string
  /** The chat's model. Saved as `model` before Sonnet became the default; that one is ignored. */
  answerModel?: string
  /** The chat's effort. Saved as `effort` before medium became the default; that one is ignored. */
  answerEffort?: string
  zoomFollowsChat?: boolean
  hideQuizChoices?: boolean
  typedQuizShare?: number
  sourceNames?: 'index' | 'file'
}

/** Apply the settings from a saved workspace, ignoring any value this version doesn't know. */
export function applySettings(saved: SavedSettings) {
  const theme = THEMES.find((t) => t.id === saved.theme)
  if (theme && theme.id !== settings.theme) setTheme(theme.id)
  const model = knownModel(saved.answerModel)
  if (model && model !== settings.model) setModel(model)
  const effort = EFFORTS.find((e) => e.id === saved.answerEffort)
  if (effort && effort.id !== settings.effort) setEffort(effort.id)
  if (typeof saved.zoomFollowsChat === 'boolean' && saved.zoomFollowsChat !== settings.zoomFollowsChat) {
    setZoomFollowsChat(saved.zoomFollowsChat)
  }
}
