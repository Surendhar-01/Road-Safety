import { createClient } from '@supabase/supabase-js'
import { environment } from '../config/environment'

const REMEMBER_KEY = 'roadsage_remember_session'

export function setRememberSession(remember: boolean) {
  try {
    localStorage.setItem(REMEMBER_KEY, remember ? 'true' : 'false')
  } catch {
    // Storage can be unavailable in private browsing modes.
  }
}

function rememberEnabled() {
  try {
    return (localStorage.getItem(REMEMBER_KEY) ?? 'true') === 'true'
  } catch {
    return true
  }
}

/**
 * Persists the Supabase session in localStorage when "Remember this session"
 * is enabled, otherwise keeps it in sessionStorage for the current tab only.
 */
const rememberAwareStorage = {
  getItem: (key: string) => (rememberEnabled() ? localStorage : sessionStorage).getItem(key),
  setItem: (key: string, value: string) => {
    const remember = rememberEnabled()
    const target = remember ? localStorage : sessionStorage
    const other = remember ? sessionStorage : localStorage
    other.removeItem(key)
    target.setItem(key, value)
  },
  removeItem: (key: string) => {
    localStorage.removeItem(key)
    sessionStorage.removeItem(key)
  },
}

export const supabase =
  environment.supabaseUrl && environment.supabaseAnonKey
    ? createClient(environment.supabaseUrl, environment.supabaseAnonKey, {
        auth: {
          persistSession: true,
          autoRefreshToken: true,
          storage: rememberAwareStorage,
        },
      })
    : null
