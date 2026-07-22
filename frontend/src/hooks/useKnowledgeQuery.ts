import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { knowledgeAPI } from '@/services/api'
import { KnowledgeSource, GraphData } from '@/types'

export const knowledgeKeys = {
  all: ['knowledge'] as const,
  sources: () => [...knowledgeKeys.all, 'sources'] as const,
  graph: () => [...knowledgeKeys.all, 'graph'] as const,
}

export function useSourcesQuery() {
  return useQuery({
    queryKey: knowledgeKeys.sources(),
    queryFn: async () => {
      const response = await knowledgeAPI.getSources()
      return Array.isArray(response) ? response : response.sources || []
    },
    staleTime: 1000 * 60 * 2,
  })
}

export function useGraphQuery() {
  return useQuery({
    queryKey: knowledgeKeys.graph(),
    queryFn: () => knowledgeAPI.getGraph(),
    staleTime: 1000 * 60 * 5,
  })
}

export function useUploadMutation() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ file, sourceType }: { file: File; sourceType?: string }) =>
      knowledgeAPI.upload(file, sourceType),
    onMutate: async ({ file, sourceType }) => {
      await queryClient.cancelQueries({ queryKey: knowledgeKeys.sources() })

      const previousSources = queryClient.getQueryData<KnowledgeSource[]>(knowledgeKeys.sources())

      const tempId = `temp-${Date.now()}`
      const tempSource: KnowledgeSource = {
        id: tempId,
        file_name: file.name,
        source_type: sourceType || 'pdf',
        file_size: file.size,
        chunks_count: 0,
        created_at: new Date().toISOString(),
        isOptimistic: true,
        status: 'uploading',
      }

      queryClient.setQueryData<KnowledgeSource[]>(knowledgeKeys.sources(), (old) => [
        tempSource,
        ...(old || []),
      ])

      return { previousSources, tempId }
    },
    onSuccess: (_data, _variables, context) => {
      queryClient.setQueryData<KnowledgeSource[]>(knowledgeKeys.sources(), (old) =>
        (old || []).map((s) =>
          s.id === context?.tempId
            ? { ...s, isOptimistic: false, status: 'success' as const }
            : s
        )
      )
      queryClient.invalidateQueries({ queryKey: knowledgeKeys.sources() })
    },
    onError: (_err, _variables, context) => {
      if (context?.previousSources) {
        queryClient.setQueryData(knowledgeKeys.sources(), context.previousSources)
      }
      queryClient.setQueryData<KnowledgeSource[]>(knowledgeKeys.sources(), (old) =>
        (old || []).map((s) =>
          s.id === context?.tempId
            ? { ...s, status: 'failed' as const }
            : s
        )
      )
    },
  })
}

export function useDeleteSourceMutation() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (sourceId: string) => knowledgeAPI.deleteSource(sourceId),
    onMutate: async (sourceId) => {
      await queryClient.cancelQueries({ queryKey: knowledgeKeys.sources() })

      const previousSources = queryClient.getQueryData<KnowledgeSource[]>(knowledgeKeys.sources())

      queryClient.setQueryData<KnowledgeSource[]>(knowledgeKeys.sources(), (old) =>
        (old || []).filter((s) => s.id !== sourceId)
      )

      return { previousSources }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: knowledgeKeys.sources() })
    },
    onError: (_err, _sourceId, context) => {
      if (context?.previousSources) {
        queryClient.setQueryData(knowledgeKeys.sources(), context.previousSources)
      }
    },
  })
}
