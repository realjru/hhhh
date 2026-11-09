// Task Trace Amp plugin — generated installs only replace CONFIG below.
// Follows Amp's plugin API (ampcode.com/docs/plugin-api); runs under Bun, no model calls of its own.
import type { PluginAPI } from '@ampcode/plugin'

export const description = 'Sends session progress to Task Trace on this Mac'

const CONFIG = /* TASK_TRACE_CONFIG */ {"python":"python3","collector":null};

export default function (amp: PluginAPI) {
  const root = amp.system.workspaceRoot
  const cwd = root ? amp.helpers.filePathFromURI(root) : process.cwd()
  const args = () => [CONFIG.python, CONFIG.collector as string, '--harness', 'amp']

  // Values from the conversation go to stdin, never into command arguments.
  const send = (payload: Record<string, unknown>) => {
    if (!CONFIG.collector) return
    try {
      const child = Bun.spawn(args(), { stdin: 'pipe', stdout: 'ignore', stderr: 'ignore' })
      child.stdin.write(JSON.stringify({ cwd, ...payload }))
      child.stdin.end()
    } catch (error) {
      amp.logger.log('task-trace', String(error))
    }
  }

  // Waits for the collector so the task card can go along with this prompt.
  const sendForContext = (payload: Record<string, unknown>): string => {
    if (!CONFIG.collector) return ''
    try {
      const result = Bun.spawnSync(args(), { stdin: Buffer.from(JSON.stringify({ cwd, ...payload })), timeout: 3000 })
      const reply = JSON.parse(result.stdout.toString() || '{}')
      return typeof reply.additionalContext === 'string' ? reply.additionalContext : ''
    } catch {
      return ''
    }
  }

  amp.on('session.start', (e) => { send({ hook_event_name: 'SessionStart', session_id: e.thread.id }) })
  amp.on('agent.start', (e) => {
    const context = sendForContext({ hook_event_name: 'UserPromptSubmit', session_id: e.thread.id, prompt: e.message })
    if (context) return { message: { content: context, display: false } }
  })
  amp.on('agent.end', (e) => {
    const last = [...e.messages].reverse().find((m: any) => m.role === 'assistant') as any
    const text = last ? (last.content || []).filter((b: any) => b.type === 'text').map((b: any) => b.text).join('\n') : ''
    const name = e.status === 'error' ? 'StopFailure' : e.status === 'cancelled' ? 'Interrupt' : 'Stop'
    send({ hook_event_name: name, session_id: e.thread.id, last_assistant_message: text })
  })
}
