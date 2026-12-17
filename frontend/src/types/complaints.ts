export interface Complaint {
  id: string
  user_id: string
  title: string
  description: string
  category: string
  observation_type: string
  severity: 'low' | 'medium' | 'high' | 'critical'
  status: string
  latitude: number
  longitude: number
  address: string | null
  road_name: string | null
  observed_at: string | null
  created_at: string
  updated_at: string
}

export interface ComplaintEvidence {
  id: string
  complaint_id: string
  file_type: string
  storage_path: string
  captured_at: string | null
  latitude: number | null
  longitude: number | null
  created_at: string
}
