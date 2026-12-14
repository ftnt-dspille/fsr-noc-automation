// Chapter 8d Part 3 pictures (nocf08-): the FortiAgent "NOC demo" space and the fault-and-fix chat.
//
// The space holds the FortiGate and FortiAnalyzer devices and the noc-lab, Fabric Studio and FortiSOAR MCP servers;
// the space is made by the engine (ensureSpace) before the pictures, so its settings show the demo profile.
// The fix chat needs the wrong_ip change pushed to the FortiGate first (approve it in ServiceNow, run the pull, Push to
// Firewall). Its writes are approved only for the demo targets: the noc-lab address fix, install and work note, and the
// Fabric Studio run on pc-1. Everything else is declined.
import { chapter, type GatedStep, type StepCtx } from 'docubot';
import { FortiagentApp, FortiagentEngine } from 'docubot/agents';

const SPACE = 'NOC demo';
const PROMPT = "pc-1 can't reach the Payroll app at https://payroll since the change went in. Why, and fix it.";
const DEVICES = ['fgt-mcp', 'mypod-faz'];
const MCP = ['noc-lab', 'fabric-studio', 'fortisoar'];

async function ensureNocSpace(): Promise<string> {
  const e = new FortiagentEngine();
  const devs = await e.devices();
  const devices: Record<string, boolean> = {};
  for (const d of devs) devices[d.deviceId] = DEVICES.includes(String(d.label));
  const mcp: Record<string, boolean> = {};
  for (const s of await e.mcpServers()) mcp[s.id] = MCP.includes(s.id);
  return e.ensureSpace(SPACE, { devices, mcp });
}

const settingsShot = (section: 'Devices' | 'MCP servers', id: string, want: string[]): GatedStep<{ text: string }> => ({
  spend: 'subscription',
  run: async (ctx: StepCtx) => {
    await ensureNocSpace();
    const app = await FortiagentApp.open({ launch: true });
    try {
      const dlg = await app.spaceSettings(SPACE, section);
      const text = await dlg.innerText();
      await ctx.shot(app.page, id);
      await app.closeSpaceSettings(SPACE);
      return { text };
    } finally { await app.close(); }
  },
  verify: (e) => want.filter((w) => !e.text.includes(w)).map((w) => `the ${section} page does not list ${w}`),
});

/**
 * What the demo allows: any noc-lab tool (the server itself limits its writes to the demo address objects, the demo package
 * and the change's work note), Fabric Studio reads plus a curl from pc-1, and FortiSOAR reads. Everything else is declined.
 */
function allowed(tool: string, input?: Record<string, unknown>): boolean {
  if (/noc-lab/i.test(tool)) return true;
  if (/fabric-studio|fabric studio/i.test(tool)) {
    if (!/\brun\b/.test(tool)) return /pods|vm\b|devices?/.test(tool) && !input?.confirm;
    return input === undefined ? true : input.device === 'pc-1' && /^curl /.test(String(input.command ?? ''));
  }
  if (/fortisoar/i.test(tool)) return /get_|find_|search_|list_|describe_|whoami/.test(tool);
  return false;
}

const fixChat: GatedStep<{ reply: string; tools: string[] }> = {
  spend: 'subscription',
  run: async (ctx: StepCtx) => {
    // The space's profile is set (and pictured) by nocf08-01/02; here it only has to exist. The engine's device list is slow
    // (~5 s a read), so re-running ensureSpace's per-item reads before a 15-minute chat only risks a fetch timeout.
    if (!(await new FortiagentEngine().spaces()).some((s) => s.name === SPACE)) throw new Error(`no "${SPACE}" space: run nocf08-01 first`);
    const app = await FortiagentApp.open({ launch: true });
    try {
      await app.enterSpace(SPACE);   // opens a new chat in the space
      await app.send(PROMPT);
      const tools: string[] = [];
      await app.runTurn({
        allow: (s, input) => allowed(s.tool, input),
        onSheet: async (s) => { tools.push(s.tool); return 'approve'; },   // runTurn presses it only when allow() passes on the engine's own input
      });
      await app.withFullConversation(async () => { await ctx.shot(app.page, 'nocf08-03-fix-chat'); }, 12_000);
      return { reply: await app.lastReply(), tools };
    } finally { await app.close(); }
  },
  verify: (e) => [
    ...(/172\.16\.30\.2\b/.test(e.reply) ? [] : ['the reply does not name the Payroll address 172.16.30.2']),
    ...(/\b200\b/.test(e.reply) ? [] : ['the reply does not show the 200 from pc-1']),
    ...(/work note/i.test(e.reply) ? [] : ['the reply does not mention the work note']),
  ],
};

export default chapter('chapter-08d-servicenow-noc-fortiagent', {
  devices: [],
  stepTimeoutMs: 20 * 60_000,   // the fix chat runs about 15 minutes (long thinking between tool rounds, a tracked install)
  policy: { name: 'noc-fortiagent', redact: true, scrubSkip: ['date-or-time'] },
  steps: {
    'nocf08-01-space-devices': settingsShot('Devices', 'nocf08-01-space-devices', DEVICES),
    'nocf08-02-space-mcp': settingsShot('MCP servers', 'nocf08-02-space-mcp', ['noc-lab', 'Fabric Studio', 'FortiSOAR']),
    'nocf08-03-fix-chat': fixChat,
  },
});
