import type { Session } from '@supabase/supabase-js'
import { supabase } from '../services/supabase'
import { useAuthStore } from '../store/authStore'
import type { Profile } from '../types/auth'
import { api } from '../services/api'

let initialized = false
let profileRequestId = 0

async function fetchProfile(): Promise<void> {
  const { session } = useAuthStore.getState()
  if (!supabase || !session?.user.id) {
    profileRequestId += 1
    useAuthStore.setState({ profile: null, profileError: '', profileLoading: false })
    return
  }

  const requestId = (profileRequestId += 1)
  useAuthStore.setState({ profileLoading: true, profileError: '' })

  try {
    try {
      const response = await api.get<{ profile: Profile }>('/api/v1/auth/me', {
        headers: { Authorization: `Bearer ${session.access_token}` },
        timeout: 12000,
      })
      if (requestId === profileRequestId) {
        useAuthStore.setState({ profile: response.data.profile, profileError: '' })
      }
      return
    } catch (error) {
      // Fall back to direct Supabase profile lookup if the backend is temporarily unreachable.
      if (error && typeof error === 'object' && 'response' in error) {
        const response = (error as { response?: { status?: number } }).response
        if (response?.status === 403) {
          await supabase.auth.signOut({ scope: 'local' })
          useAuthStore.setState({ profile: null, profileError: 'This account is suspended. Contact RoadSage support for help.' })
          return
        }
      }
    }

    const { data, error } = await supabase
      .from('profiles')
      .select('*')
      .eq('id', session.user.id)
      .maybeSingle()

    if (error) throw error
    if (!data) throw new Error('Your account profile was not found.')
    if (requestId === profileRequestId) {
      useAuthStore.setState({ profile: data as Profile, profileError: '' })
    }
  } catch (error) {
    if (requestId === profileRequestId) {
      useAuthStore.setState({
        profile: null,
        profileError: error instanceof Error ? error.message : 'Could not load the account profile.',
      })
    }
  } finally {
    if (requestId === profileRequestId) {
      useAuthStore.setState({ profileLoading: false })
    }
  }
}

function handleSession(nextSession: Session | null): void {
  const state = useAuthStore.getState()
  const previousUserId = state.session?.user.id
  const nextUserId = nextSession?.user.id
  useAuthStore.setState({ session: nextSession })

  if (!nextSession) {
    profileRequestId += 1
    useAuthStore.setState({ profile: null, profileLoading: false, profileError: '' })
    return
  }

  const sameUser = previousUserId === nextUserId
  const needsProfile = !state.profile && !state.profileLoading
  if (!sameUser || needsProfile) {
    void fetchProfile()
  }
}

/**
 * Starts the single app-wide Supabase auth listener and initial profile load.
 * Call once from the app entry point.
 */
export function initializeAuth(): void {
  if (initialized) return
  initialized = true

  if (!supabase) {
    useAuthStore.setState({ loading: false })
    return
  }

  supabase.auth.getSession().then(({ data }) => {
    handleSession(data.session)
    useAuthStore.setState({ loading: false })
  })

  supabase.auth.onAuthStateChange((_event, nextSession) => {
    handleSession(nextSession)
    useAuthStore.setState({ loading: false })
  })
}

async function signOut(): Promise<void> {
  if (supabase) {
    try {
      await supabase.auth.signOut()
    } catch {
      await supabase.auth.signOut({ scope: 'local' }).catch(() => undefined)
    }
  }
  profileRequestId += 1
  useAuthStore.setState({
    session: null,
    profile: null,
    loading: false,
    profileLoading: false,
    profileError: '',
  })
}

export function useAuth() {
  const session = useAuthStore((state) => state.session)
  const profile = useAuthStore((state) => state.profile)
  const loading = useAuthStore((state) => state.loading)
  const profileLoading = useAuthStore((state) => state.profileLoading)
  const profileError = useAuthStore((state) => state.profileError)

  return {
    session,
    profile,
    loading,
    profileLoading,
    profileError,
    refreshProfile: fetchProfile,
    signOut,
  }
}
