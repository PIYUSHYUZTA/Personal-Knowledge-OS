import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { auraAPI } from '@/services/api'
import { AuraMessage } from '@/types'

export const auraKeys = {
  all: ['aura'] as const,
  history: () => [...auraKeys.all, 'history'] as const,
  state: () => [...auraKeys.all, 'state'] as const,
}

export function useAuraHistoryQuery() {
  return useQuery({
    queryKey: auraKeys.history(),
    queryFn: async () => {
      const response = await auraAPI.getConversationHistory()
      return response.messages || response.conversations || []
    },
    staleTime: 1000 * 60 * 1,
  })
}

export function useAuraStateQuery() {
  return useQuery({
    queryKey: auraKeys.state(),
    queryFn: () => auraAPI.getState(),
    staleTime: 1000 * 60 * 5,
  })
}

export function useSendMessageMutation() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (message: string) => auraAPI.sendMessage(message),
    onMutate: async (message) => {
      await queryClient.cancelQueries({ queryKey: auraKeys.history() })

      const previousMessages = queryClient.getQueryData<AuraMessage[]>(auraKeys.history())

      const auraState = queryClient.getQueryData<any>(auraKeys.state())
      const tempId = `temp-${Date.now()}`
      const optimisticMessage: AuraMessage = {
        id: tempId,
        user_message: message,
        aura_response: 'Thinking...',
        persona_used: auraState?.current_persona || 'advisor',
        retrieved_knowledge: [],
        confidence_score: 1.0,
        created_at: new Date().toISOString(),
        isOptimistic: true,
      }

      queryClient.setQueryData<AuraMessage[]>(auraKeys.history(), (old) => [
        ...(old || []),
        optimisticMessage,
      ])

      return { previousMessages, tempId }
    },
    onSuccess: (response, _message, context) => {
      queryClient.setQueryData<AuraMessage[]>(auraKeys.history(), (old) =>
        (old || []).map((m) =>
          m.id === context?.tempId ? { ...response, isOptimistic: false } : m
        )
      )
    },
    onError: (_err, _message, context) => {
      queryClient.setQueryData<AuraMessage[]>(auraKeys.history(), (old) =>
        (old || []).map((m) =>
          m.id === context?.tempId
            ? {
                ...m,
                aura_response: '⚠️ Connection lost. AURA could not generate a response.',
                error: 'Failed to send',
              }
            : m
        )
      )
      setTimeout(() => {
        queryClient.setQueryData<AuraMessage[]>(auraKeys.history(), (old) =>
          (old || []).filter((m) => m.id !== context?.tempId)
        )
      }, 5000)
    },
  })
}
