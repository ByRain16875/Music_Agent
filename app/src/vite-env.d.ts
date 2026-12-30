interface ImportMetaEnv {
  readonly VITE_API_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

interface Window {
  desktop?: {
    platform: string
    workspace: (action: string, attempt?: string) => Promise<import('./api').LoginResult>
    music: (token: string, params: object) => Promise<{ data?: unknown; expired?: boolean; platformExpired?: boolean; error?: string }>
  }
}
