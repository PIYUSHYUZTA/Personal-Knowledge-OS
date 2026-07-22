import React, { createContext, useContext, ReactNode } from 'react'
import {
  useAuraHistoryQuery,
  useAuraStateQuery,
  useSendMessageMutation,
} from '@/hooks/useAuraQuery'
import { AuraMessage, AuraState } from '@/types'

interface AuraContextType {
  messages: AuraMessage[]
  auraState: AuraState | null
  isLoading: boolean
  error: string | null
  sendMessage: (message: string) => Promise<void>
  getHistory: () => Promise<void>
  getState: () => Promise<void>
  clearError: () => void
  addSystemMessage: (message: string) => Promise<void>
}

const AuraContext = createContext<AuraContextType | undefined>(undefined)

export const AuraProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const historyQuery = useAuraHistoryQuery()
  const stateQuery = useAuraStateQuery()
  const sendMutation = useSendMessageMutation()

  const messages = historyQuery.data ?? []
  const auraState = stateQuery.data ?? null
  const isLoading = historyQuery.isLoading || stateQuery.isLoading || sendMutation.isPending
  const error = historyQuery.error ? 'Failed to fetch history' : stateQuery.error ? 'Failed to fetch AURA state' : null

  const sendMessage = async (message: string) => {
    await sendMutation.mutateAsync(message)
  }

  const getHistory = async () => {
    await historyQuery.refetch()
  }

  const getState = async () => {
    await stateQuery.refetch()
  }

  const addSystemMessage = async (message: string) => {
    await sendMessage(message)
  }

  const clearError = () => {}

  return (
    <AuraContext.Provider
      value={{
        messages,
        auraState,
        isLoading,
        error,
        sendMessage,
        getHistory,
        getState,
        clearError,
        addSystemMessage,
      }}
    >
      {children}
    </AuraContext.Provider>
  )
}

export const useAura = () => {
  const context = useContext(AuraContext)
  if (!context) {
    throw new Error('useAura must be used within AuraProvider')
  }
  return context
}
