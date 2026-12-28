/** Canonical daily views. IDs retain the existing wired workspace routes. */
export const dailyViews = [
  { id: 'companion', label: 'Companion / Chat', tabs: [{id:'chat',label:'Chat'}, {id:'voice',label:'Voice'}, {id:'music',label:'Music'}] },
  { id: 'capture-notes', label: 'Capture & Notes', tabs: [{id:'capture',label:'Live Capture'}, {id:'notes',label:'Notes / Text Notes'}] },
  { id: 'agenda', label: 'Agenda & Tasks', tabs: [{id:'overview',label:'Home Agenda'}, {id:'calendar',label:'Calendar'}, {id:'tasks',label:'Tasks'}, {id:'learning',label:'Learning'}] },
  { id: 'knowledge-projects', label: 'Knowledge & Projects', tabs: [{id:'knowledge',label:'Library'}, {id:'projects',label:'Projects'}, {id:'memory',label:'Memory'}] },
  { id: 'agent', label: 'Agent & Automations', tabs: [{id:'automations',label:'Automations'}, {id:'plugins',label:'Plugins'}, {id:'shortcuts',label:'Shortcuts'}, {id:'models',label:'Models'}, {id:'resources',label:'Resources'}, {id:'settings',label:'Settings'}] },
] as const;
export function viewFor(section: string) {
  return dailyViews.find(view => view.tabs.some(tab => tab.id === section)) ?? dailyViews[0];
}
