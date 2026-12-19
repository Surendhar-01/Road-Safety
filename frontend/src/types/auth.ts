export type UserRole = 'citizen' | 'authority' | 'admin'

export interface Profile {
  id: string
  full_name: string | null
  email: string | null
  phone_number: string | null
  role: UserRole
  citizen_category: string | null
  profile_image_url: string | null
  account_status?: 'active' | 'suspended'
  last_login_at?: string | null
  authority_approval_status?: 'not_applicable' | 'pending' | 'approved' | 'rejected'
  created_at: string
  updated_at: string
}
