import { create } from 'zustand'
import type { Session } from '@supabase/supabase-js'
import type { Profile } from '../types/auth'

interface AuthState {
  session: Session | null
  profile: Profile | null
  loading: boolean
  profileLoading: boolean
  profileError: string
}

export const useAuthStore = create<AuthState>(() => ({
  session: null,
  profile: null,
  loading: true,
  profileLoading: false,
  profileError: '',
}))
