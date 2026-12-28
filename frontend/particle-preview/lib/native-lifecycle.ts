/** A native minimize hint complements the document visibility state. */
export function decorativeRenderingPaused(): boolean {
  return typeof document !== 'undefined' &&
    (document.hidden || document.documentElement?.dataset.mosaicNativeMinimized === 'true')
}

export function observeDecorativeVisibility(listener: () => void): () => void {
  document.addEventListener('visibilitychange', listener)
  window.addEventListener('mosaic-native-visibility', listener)
  return () => {
    document.removeEventListener('visibilitychange', listener)
    window.removeEventListener('mosaic-native-visibility', listener)
  }
}

export type QuitBridge = { invoke:(command:'request_clean_quit')=>Promise<unknown> };
export async function requestCleanQuit(bridge?:QuitBridge|null):Promise<'native_quit_requested'|'browser_only'|'native_quit_failed'> {
  const native=bridge===undefined && typeof window!=='undefined'
    ? (window as Window & {__TAURI_INTERNALS__?:QuitBridge}).__TAURI_INTERNALS__ : bridge;
  if(!native)return 'browser_only';
  try{await native.invoke('request_clean_quit');return 'native_quit_requested';}catch{return 'native_quit_failed';}
}
