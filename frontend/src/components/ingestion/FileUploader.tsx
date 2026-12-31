import React, { useRef, useState, useEffect } from 'react'
import { UploadCloud, File as FileIcon, X, CheckCircle2, Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { motion, AnimatePresence } from 'framer-motion'
import { useDesktopStore } from '@/store/useDesktopStore'
import { useAura } from '@/context/AuraContext'
import { useKnowledge } from '@/context/KnowledgeContext'
import { KnowledgeSource } from '@/types'

export default function FileUploader() {
  const [isDragging, setIsDragging] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // ── Bridge to Zustand + AuraContext + KnowledgeContext ──────
  const { addUploadedFile, openWindow } = useDesktopStore()
  const { addSystemMessage } = useAura()
  const { sources, uploadFile, deleteSource, getSources } = useKnowledge()

  // Fetch actual document sources from server on mount
  useEffect(() => {
    getSources()
  }, [])

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault()
    setIsDragging(true)
  }

  const handleDragLeave = () => {
    setIsDragging(false)
  }

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setIsDragging(false)
    const files = e.dataTransfer.files
    handleFiles(files)
  }

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files
    if (files) {
      handleFiles(files)
    }
  }

  const handleFiles = (files: FileList) => {
    Array.from(files).forEach(async (file) => {
      const ext = file.name.split('.').pop()?.toLowerCase() || 'pdf'
      try {
        // Triggers optimistic upload: UI shows file instantly, server call happens in background.
        // uploadFile now waits for server confirmation and throws on failure.
        await uploadFile(file, ext)

        // Only after server confirms success:
        addUploadedFile({ name: file.name, size: file.size })
        addSystemMessage(
          `📄 **File received: ${file.name}** (${(file.size / 1024).toFixed(1)} KB)\n\n` +
          `Upload complete. Content is being indexed into the knowledge graph.\n` +
          `You can now ask me questions about this document.`
        )
      } catch (err) {
        console.error("Ingestion failed in file drop:", err)
        // Rollback is handled by React Query's onError in useUploadMutation.
        // The optimistic source is marked as "failed" with a visible ✗ in the UI.
      }
    })

    // Open the AURA chat window to view sync results
    openWindow('aura', 'AURA Intelligence', 'aura')
  }

  return (
    <div className="w-full">
      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={cn(
          "w-full border-2 border-dashed rounded-xl p-10 flex flex-col items-center justify-center transition-all duration-300 group cursor-pointer relative overflow-hidden",
          isDragging
            ? "border-[#FF5722] bg-[#FF5722]/5 scale-[1.02]"
            : "border-[#27272A] bg-[#1A1B22]/40 hover:bg-[#1A1B22]/60 hover:border-[#FF5722]/50"
        )}
        onClick={() => fileInputRef.current?.click()}
      >
        <input
          ref={fileInputRef}
          type="file"
          multiple
          onChange={handleFileSelect}
          className="hidden"
        />

        <div className={cn(
          "w-12 h-12 rounded-full flex items-center justify-center mb-4 transition-all duration-300",
          isDragging ? "bg-[#FF5722] text-white shadow-[0_0_20px_rgba(255,87,34,0.4)] scale-110" : "bg-[#27272A]/50 text-[#A1A1AA] group-hover:text-[#FF5722] group-hover:bg-[#FF5722]/10"
        )}>
          <UploadCloud size={24} />
        </div>

        <h3 className="text-sm font-medium text-[#ECECEF] mb-1">Click to upload or drag and drop</h3>
        <p className="text-xs text-[#71717A] text-center max-w-xs">
          PDF, Word, Markdown, or TXT files (max. 50 MB)
        </p>
      </div>

      {/* Uploaded Files List */}
      <AnimatePresence>
        {sources.length > 0 && (
          <motion.div 
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="mt-6 space-y-3 relative z-10"
          >
            <h4 className="text-[11px] font-semibold text-[#71717A] uppercase tracking-wider">Uploaded Documents</h4>
            <div className="max-h-48 overflow-y-auto space-y-2 pr-2">
              <AnimatePresence mode="popLayout">
                {sources.map((s: KnowledgeSource, i: number) => {
                  const isUploading = s.status === 'uploading'
                  const isFailed = s.status === 'failed'
                  const displaySize = s.file_size ? (s.file_size / 1024).toFixed(1) + ' KB' : '0.0 KB'
                  
                  return (
                    <motion.div 
                      initial={{ opacity: 0, x: -10 }}
                      animate={{ opacity: 1, x: 0 }}
                      exit={{ opacity: 0, x: 10 }}
                      transition={{ delay: i * 0.05 }}
                      key={s.id}
                      className={cn(
                        "flex items-center justify-between p-3 rounded-lg border bg-[#1A1B22]/60 backdrop-blur-sm transition-all duration-300 group",
                        isFailed 
                          ? "border-red-500/40 bg-red-500/5" 
                          : isUploading 
                            ? "border-[#FF5722]/40 bg-[#FF5722]/5 animate-pulse" 
                            : "border-[#27272A]/60 hover:border-[#27272A]"
                      )}
                    >
                      <div className="flex items-center gap-3">
                        <div className={cn(
                          "w-8 h-8 rounded-md flex items-center justify-center",
                          isFailed 
                            ? "bg-red-500/10 text-red-400"
                            : isUploading 
                              ? "bg-[#FF5722]/10 text-[#FF5722]" 
                              : "bg-emerald-500/10 text-emerald-400"
                        )}>
                          {isUploading ? (
                            <Loader2 size={16} className="animate-spin" />
                          ) : (
                            <FileIcon size={16} />
                          )}
                        </div>
                        <div>
                          <p className={cn(
                            "text-sm font-medium line-clamp-1",
                            isFailed ? "text-red-400" : "text-[#ECECEF]"
                          )}>{s.file_name}</p>
                          <p className="text-[11px] text-[#71717A]">
                            {displaySize} — {isUploading ? (
                              <span className="text-[#FF5722] font-mono">Uploading...</span>
                            ) : isFailed ? (
                              <span className="text-red-400 font-mono">Failed ❌</span>
                            ) : (
                              <span className="text-emerald-400">Indexed ✓</span>
                            )}
                          </p>
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        {!isUploading && !isFailed && (
                          <CheckCircle2 size={16} className="text-emerald-400 opacity-0 group-hover:opacity-100 transition-opacity" />
                        )}
                        <button 
                          onClick={(e) => { 
                            e.stopPropagation(); 
                            if (!isUploading) deleteSource(s.id) 
                          }}
                          disabled={isUploading}
                          className={cn(
                            "p-1.5 rounded-md text-[#71717A] hover:text-red-400 hover:bg-red-500/10 transition-colors cursor-pointer",
                            isUploading && "opacity-30 cursor-not-allowed"
                          )}
                        >
                          <X size={14} />
                        </button>
                      </div>
                    </motion.div>
                  )
                })}
              </AnimatePresence>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
