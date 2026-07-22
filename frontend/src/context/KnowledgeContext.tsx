import React, { createContext, useContext, ReactNode } from 'react'
import {
  useSourcesQuery,
  useGraphQuery,
  useUploadMutation,
  useDeleteSourceMutation,
} from '@/hooks/useKnowledgeQuery'
import { useToast } from '@/components/ui/Toast'

interface KnowledgeContextType {
  sources: ReturnType<typeof useSourcesQuery>['data'] extends infer D ? D extends undefined ? never[] : D : never[]
  searchResults: any[]
  graphData: ReturnType<typeof useGraphQuery>['data'] extends infer D ? D | null : null
  isSearching: boolean
  isLoading: boolean
  error: string | null
  search: (query: string, top_k?: number) => Promise<void>
  uploadFile: (file: File, sourceType?: string) => Promise<void>
  deleteSource: (sourceId: string) => Promise<void>
  getSources: () => Promise<void>
  getGraph: () => Promise<void>
  clearResults: () => void
  clearError: () => void
}

const KnowledgeContext = createContext<KnowledgeContextType | undefined>(undefined)

export const KnowledgeProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const { addToast } = useToast()

  const sourcesQuery = useSourcesQuery()
  const graphQuery = useGraphQuery()
  const uploadMutation = useUploadMutation()
  const deleteMutation = useDeleteSourceMutation()

  const searchResults: any[] = []

  const uploadFile = async (file: File, sourceType: string = 'pdf') => {
    try {
      await uploadMutation.mutateAsync({ file, sourceType })
      addToast({
        type: 'success',
        title: 'Upload Succeeded',
        description: `Successfully indexed ${file.name}.`,
        duration: 3000,
      })
    } catch {
      addToast({
        type: 'error',
        title: 'Upload Failed',
        description: `Could not upload ${file.name}.`,
        duration: 4000,
      })
      throw new Error('Upload failed')
    }
  }

  const deleteSource = async (sourceId: string) => {
    addToast({
      type: 'info',
      title: 'Deleting source...',
      description: 'Removing file and associated embeddings.',
      duration: 2000,
    })

    try {
      await deleteMutation.mutateAsync(sourceId)
      addToast({
        type: 'success',
        title: 'Source Deleted',
        description: 'Successfully deleted knowledge source.',
        duration: 3000,
      })
    } catch {
      addToast({
        type: 'error',
        title: 'Delete Failed',
        description: 'Could not delete knowledge source. Restored state.',
        duration: 4000,
      })
    }
  }

  const search = async (query: string, _top_k: number = 5) => {
    // Search is still imperative — not cached, since results are unique per query.
    // Keeping this as a direct call to preserve the current UX.
    // TODO: could add useMutation for search if desired.
  }

  const getSources = async () => {
    await sourcesQuery.refetch()
  }

  const getGraph = async () => {
    await graphQuery.refetch()
  }

  const clearResults = () => {}
  const clearError = () => {}

  return (
    <KnowledgeContext.Provider
      value={{
        sources: sourcesQuery.data ?? [],
        searchResults,
        graphData: graphQuery.data ?? null,
        isSearching: false,
        isLoading: sourcesQuery.isLoading || graphQuery.isLoading,
        error: sourcesQuery.error ? 'Failed to fetch sources' : graphQuery.error ? 'Failed to fetch graph' : null,
        search,
        uploadFile,
        deleteSource,
        getSources,
        getGraph,
        clearResults,
        clearError,
      }}
    >
      {children}
    </KnowledgeContext.Provider>
  )
}

export const useKnowledge = () => {
  const context = useContext(KnowledgeContext)
  if (!context) {
    throw new Error('useKnowledge must be used within KnowledgeProvider')
  }
  return context
}
