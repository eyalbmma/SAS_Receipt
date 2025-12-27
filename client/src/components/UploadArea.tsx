import { useState, useRef, useEffect } from "react";
import type { Receipt, ParseMode } from "../types/receipt";
import { parseReceipts, type ParseReceiptsResponse, type ServerErrorInfo } from "../api/client";
import { processImages, isSupportedImageType, type ProcessedImage } from "../utils/imageProcessor";
import { ParseModeSelector } from "./ParseModeSelector";

interface UploadAreaProps {
  onParsed?: (receipts: Receipt[]) => void; // Optional - we use onAfterUpload for API refresh
  onError: (message: string) => void;
  onAfterUpload?: () => void; // This triggers GET /api/receipts refresh in parent
  onApiResponse?: (fullResponse: ParseReceiptsResponse) => void; // Callback with full API response for QA
}

interface FileError {
  filename?: string;
  error_message: string;
  code?: string;
  message?: string;
}

interface FileWithInfo {
  originalFile: File;
  processedImage: ProcessedImage | null;
  isProcessing: boolean;
  error: string | null;
  uploadedReceipt?: Receipt | null; // Receipt returned from server after upload
  serverError?: ServerErrorInfo | null; // Server error for this specific file
}

export function UploadArea({ onParsed, onError, onAfterUpload, onApiResponse }: UploadAreaProps) {
  const [filesWithInfo, setFilesWithInfo] = useState<FileWithInfo[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [isParsing, setIsParsing] = useState(false);
  const [progressStep, setProgressStep] = useState(0);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [fileErrors, setFileErrors] = useState<FileError[]>([]);
  const [debugTimings, setDebugTimings] = useState(false);
  const [parseMode, setParseMode] = useState<ParseMode>("vision");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const progressTimerRef = useRef<number | null>(null);

  const handleFileSelect = async (selectedFiles: FileList | null) => {
    if (!selectedFiles) return;
    const fileArray = Array.from(selectedFiles);
    
    // Validate file types
    const invalidFiles: string[] = [];
    const validFiles: File[] = [];
    
    fileArray.forEach((file) => {
      if (!isSupportedImageType(file)) {
        invalidFiles.push(file.name);
      } else {
        validFiles.push(file);
      }
    });
    
    if (invalidFiles.length > 0) {
      const msg = `Unsupported file type(s): ${invalidFiles.join(", ")}. Supported: JPG, PNG, WEBP`;
      setErrorMessage(msg);
      onError(msg);
    }
    
    if (validFiles.length === 0) return;
    
    // Initialize files with processing state
    const newFiles: FileWithInfo[] = validFiles.map((file) => ({
      originalFile: file,
      processedImage: null,
      isProcessing: true,
      error: null,
    }));
    
    setFilesWithInfo((prev) => [...prev, ...newFiles]);
    
    // Process images asynchronously
    validFiles.forEach(async (file, index) => {
      const actualIndex = filesWithInfo.length + index;
      try {
        // Process image
        const processed = await processImage(file);
        
        setFilesWithInfo((prev) => {
          const updated = [...prev];
          updated[actualIndex] = {
            ...updated[actualIndex],
            processedImage: processed,
            isProcessing: false,
          };
          return updated;
        });
      } catch (err) {
        const errorMsg = err instanceof Error ? err.message : "Failed to process image";
        setFilesWithInfo((prev) => {
          const updated = [...prev];
          updated[actualIndex] = {
            ...updated[actualIndex],
            isProcessing: false,
            error: errorMsg,
          };
          return updated;
        });
      }
    });
  };
  
  const processImage = async (file: File): Promise<ProcessedImage> => {
    return (await processImages([file]))[0];
  };

  // Cleanup timer on unmount
  useEffect(() => {
    return () => {
      if (progressTimerRef.current !== null) {
        clearInterval(progressTimerRef.current);
        progressTimerRef.current = null;
      }
    };
  }, []);

  /**
   * Start fake progress animation
   * Progresses from current value to 90% smoothly
   */
  const startFakeProgress = () => {
    // Clear any existing timer
    if (progressTimerRef.current !== null) {
      clearInterval(progressTimerRef.current);
    }

    // Start from 0
    let currentProgress = 0;
    setProgressStep(0);
    setStatusMessage("Uploading & sending to server...");

    progressTimerRef.current = window.setInterval(() => {
      // Increment by 1-2% each interval (random for more natural feel)
      const increment = 1 + Math.random();
      currentProgress = Math.min(currentProgress + increment, 90);
      setProgressStep(currentProgress);

      // Update status message at different stages
      if (currentProgress < 30) {
        setStatusMessage("Uploading & sending to server...");
      } else if (currentProgress >= 30 && currentProgress < 70) {
        setStatusMessage("Processing your receipts with AI...");
      } else if (currentProgress >= 70) {
        setStatusMessage("Finalizing...");
      }

      // Stop at 90% (wait for real API response to reach 100%)
      if (currentProgress >= 90) {
        if (progressTimerRef.current !== null) {
          clearInterval(progressTimerRef.current);
          progressTimerRef.current = null;
        }
      }
    }, 100); // Update every 100ms
  };

  /**
   * Stop progress and reset
   */
  const stopProgress = () => {
    if (progressTimerRef.current !== null) {
      clearInterval(progressTimerRef.current);
      progressTimerRef.current = null;
    }
    setIsParsing(false);
    setProgressStep(0);
    setStatusMessage(null);
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = () => {
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    handleFileSelect(e.dataTransfer.files);
  };

  const handleUpload = async () => {
    if (filesWithInfo.length === 0) {
      setErrorMessage("Please select at least one file.");
      return;
    }
    
    // Filter out files that are still processing or have errors
    const readyFiles = filesWithInfo.filter(
      (f) => !f.isProcessing && !f.error && f.processedImage !== null
    );
    
    if (readyFiles.length === 0) {
      const processingCount = filesWithInfo.filter((f) => f.isProcessing).length;
      const errorCount = filesWithInfo.filter((f) => f.error).length;
      
      let msg = "No files ready to upload.";
      if (processingCount > 0) msg += ` ${processingCount} file(s) still processing.`;
      if (errorCount > 0) msg += ` ${errorCount} file(s) have errors.`;
      
      setErrorMessage(msg);
      onError(msg);
      return;
    }
    
    // Get processed files
    const filesToUpload = readyFiles
      .map((f) => f.processedImage!.file)
      .filter((f): f is File => f !== null);

    try {
      setErrorMessage(null);
      setFileErrors([]);
      setIsParsing(true);
      setProgressStep(0);
      setStatusMessage("Starting upload...");

      // Start fake progress animation
      startFakeProgress();

      // DEV ONLY: Debug helper to simulate low-contrast error
      // Set this to true to test low-contrast error handling without hitting the backend
      const DEBUG_SIMULATE_LOW_CONTRAST = false; // Change to true to enable
      
      let apiResult: Awaited<ReturnType<typeof parseReceipts>>;
      let client_total_ms: number | null = null;
      
      if (parseMode === "fast") {
        // Measure end-to-end client timing for FAST mode only
        const t0 = performance.now();
        
        if (DEBUG_SIMULATE_LOW_CONTRAST && filesToUpload.length > 0) {
          // Simulate a low-contrast error for the first file
          apiResult = {
            success: true,
            status: 200,
            data: {
              receipts: [],
              errors: [
                {
                  filename: filesToUpload[0].name,
                  code: "image_contrast_too_low",
                  message: "The image is too faded / low-contrast for reliable reading. Please upload a clearer photo or a higher-quality scan.",
                  error_message: "The image is too faded / low-contrast for reliable reading. Please upload a clearer photo or a higher-quality scan.",
                  details: {
                    measured_contrast: 7.5,
                  },
                },
              ],
            },
          };
        } else {
          // Call API
          apiResult = await parseReceipts(filesToUpload, parseMode, debugTimings);
        }
        
        const t1 = performance.now();
        client_total_ms = Math.round(t1 - t0);
      } else {
        // VISION mode: no timing measurement
        if (DEBUG_SIMULATE_LOW_CONTRAST && filesToUpload.length > 0) {
          // Simulate a low-contrast error for the first file
          apiResult = {
            success: true,
            status: 200,
            data: {
              receipts: [],
              errors: [
                {
                  filename: filesToUpload[0].name,
                  code: "image_contrast_too_low",
                  message: "The image is too faded / low-contrast for reliable reading. Please upload a clearer photo or a higher-quality scan.",
                  error_message: "The image is too faded / low-contrast for reliable reading. Please upload a clearer photo or a higher-quality scan.",
                  details: {
                    measured_contrast: 7.5,
                  },
                },
              ],
            },
          };
        } else {
          // Call API
          apiResult = await parseReceipts(filesToUpload, parseMode, debugTimings);
        }
      }
      
      // Handle network/server errors (5xx, fetch failures)
      if (!apiResult.success) {
        // Stop progress immediately on error
        stopProgress();
        
        // Show generic network/server error banner
        const networkErrorMsg = "We had a temporary problem contacting the server. Please try again in a few seconds.";
        setErrorMessage(networkErrorMsg);
        onError(networkErrorMsg);
        setFileErrors([]);
        return;
      }
      
      // Success case: we have data (status 200 or 422)
      const result = apiResult.data!;
      
      // Pass full API response to parent for QA/download
      if (onApiResponse) {
        onApiResponse(result);
      }
      
      // Stop fake progress and jump to 100%
      if (progressTimerRef.current !== null) {
        clearInterval(progressTimerRef.current);
        progressTimerRef.current = null;
      }
      
      setProgressStep(100);
      
      // Handle response format
      const errors = result.errors || [];
      let receipts = result.receipts || [];
      
      // Attach client timing and filename for FAST mode receipts only
      if (parseMode === "fast" && client_total_ms !== null) {
        receipts = receipts.map((receipt) => {
          if (receipt.mode === "fast") {
            const updatedReceipt = { ...receipt, client_total_ms };
            // Handle filename: prefer server-provided, fallback to uploaded file name if single file
            if (!updatedReceipt.uploaded_filename && !updatedReceipt.original_filename) {
              if (filesToUpload.length === 1) {
                updatedReceipt.uploaded_filename = filesToUpload[0].name;
              }
            }
            return updatedReceipt;
          }
          return receipt;
        });
      }
      
      // Count duplicates and new receipts
      const duplicateCount = receipts.filter((r) => r.is_duplicate === true).length;
      const newCount = receipts.filter((r) => r.is_duplicate !== true).length;
      const cachedCount = receipts.filter((r) => r.source === "cache").length;
      
      // Update status message based on results
      if (receipts.length > 0) {
        if (errors.length > 0) {
          setStatusMessage(`Done! ${receipts.length} receipt(s) processed, ${errors.length} error(s).`);
        } else if (duplicateCount > 0 && newCount > 0) {
          setStatusMessage(`Done! ${newCount} new receipt(s), ${duplicateCount} duplicate(s).`);
        } else if (duplicateCount > 0) {
          setStatusMessage(`Done! ${duplicateCount} duplicate receipt(s) detected.`);
        } else if (cachedCount > 0 && newCount > 0) {
          setStatusMessage(`Done! ${newCount} new receipt(s), ${cachedCount} from cache.`);
        } else if (cachedCount > 0) {
          setStatusMessage(`Done! ${cachedCount} receipt(s) from cache.`);
        } else {
          setStatusMessage("Done! Your receipts are ready.");
        }
      } else if (errors.length > 0) {
        setStatusMessage("Processing completed with errors.");
      } else {
        setStatusMessage("Done! Your receipts are ready.");
      }

      // Wait a moment to show 100% completion, then hide progress and show results
      setTimeout(() => {
        setIsParsing(false);
        setProgressStep(0);
        setStatusMessage(null);

        // Filter out duplicates - DO NOT add them to state
        const nonDuplicateReceipts = receipts.filter((r) => r.is_duplicate !== true);
        
        // Now show results - call callbacks only after progress is hidden
        // Only pass non-duplicate receipts to onParsed
        if (onParsed && nonDuplicateReceipts.length > 0) {
          onParsed(nonDuplicateReceipts);
        }

        // Store file-specific errors and duplicate notices for display
        const allFileMessages: FileError[] = [];
        
        // Build error map by filename for per-file error display
        const errorByFilename: Record<string, ServerErrorInfo> = {};
        errors.forEach((e) => {
          const filename = e.filename || "Unknown file";
          errorByFilename[filename] = e;
        });
        
        // Update filesWithInfo to include server errors per file
        setFilesWithInfo((prev) =>
          prev.map((fileInfo) => {
            const serverError = errorByFilename[fileInfo.originalFile.name];
            return {
              ...fileInfo,
              serverError: serverError || null,
            };
          })
        );
        
        // Add actual errors with user-friendly messages for banner display
        if (errors.length > 0) {
          errors.forEach((error) => {
            const filename = error.filename || "Unknown file";
            let userMessage: string;
            
            // Map server error codes to user-friendly messages
            if (error.code === "image_contrast_too_low") {
              userMessage = "This photo is too faded / low-contrast for reliable reading. Please take a clearer photo or upload a higher-quality scan of the receipt.";
            } else if (error.message) {
              userMessage = error.message;
            } else if (error.error_message) {
              userMessage = error.error_message;
            } else {
              userMessage = "We couldn't parse this receipt. Please try again or upload a clearer photo.";
            }
            
            allFileMessages.push({
              filename: filename,
              error_message: userMessage,
              code: error.code,
              message: error.message || userMessage,
            });
          });
          
          // Only show generic error summary if there are errors without specific messages
          const hasSpecificErrors = errors.some(e => e.code === "image_contrast_too_low");
          if (!hasSpecificErrors) {
            const errorSummary = errors.length === 1 
              ? `${errors[0].filename || "File"}: ${errors[0].error_message || errors[0].message || "Failed to process"}`
              : `${errors.length} file(s) failed to process`;
            onError(errorSummary);
          }
        }
        
        // Add duplicate notices for receipts marked as duplicates
        // Map uploaded files to receipts - assume order is preserved
        const duplicateReceipts = receipts.filter((r) => r.is_duplicate === true);
        if (duplicateReceipts.length > 0) {
          duplicateReceipts.forEach((receipt) => {
            // Find the corresponding uploaded file by matching index or original_filename
            // First try to find by index (assuming order is preserved)
            let uploadedFileName: string = "Unknown file";
            
            // Try to find the file that matches this receipt
            // Check if we can match by index (assuming order is preserved)
            const allReceiptsIndex = receipts.indexOf(receipt);
            if (allReceiptsIndex >= 0 && allReceiptsIndex < filesToUpload.length) {
              uploadedFileName = filesToUpload[allReceiptsIndex].name;
            } else {
              // Fallback: try to find by original_filename match
              const matchingFile = filesToUpload.find(f => 
                f.name === receipt.original_filename || 
                receipt.original_filename?.includes(f.name) ||
                f.name.includes(receipt.original_filename || "")
              );
              if (matchingFile) {
                uploadedFileName = matchingFile.name;
              } else if (receipt.original_filename) {
                uploadedFileName = receipt.original_filename;
              }
            }
            
            if (receipt.existing_filename) {
              allFileMessages.push({
                filename: uploadedFileName || undefined,
                error_message: `${uploadedFileName} was not added. This receipt is already processed as ${receipt.existing_filename}.`,
              });
            }
          });
        }
        
        setFileErrors(allFileMessages);

        setFilesWithInfo([]);
        
        // Trigger refresh of receipts list via onAfterUpload callback
        if (onAfterUpload) {
          onAfterUpload();
        }
      }, 500); // Show 100% for 500ms before hiding
      
    } catch (err: any) {
      console.error(err);
      const errorMsg = err instanceof Error ? err.message : "Unexpected error while parsing receipts.";
      
      // Stop progress immediately on error
      stopProgress();
      
      // Clear file-specific errors on general error
      setFileErrors([]);
      
      // Handle specific error types
      if (
        errorMsg === "MISSING_OR_INVALID_PHONE" ||
        errorMsg === "INVALID_PHONE"
      ) {
        const msg = "Missing or invalid phone number. Please enter a valid phone to continue.";
        setErrorMessage(msg);
        onError(msg);
      } else if (errorMsg === "RATE_LIMIT") {
        const msg = "You have reached your rate limit. Please try again later.";
        setErrorMessage(msg);
        onError(msg);
      } else if (errorMsg === "SERVER_ERROR") {
        const msg = "Server error while uploading receipts. Please try again.";
        setErrorMessage(msg);
        onError(msg);
      } else if (errorMsg.includes("Free limit") || errorMsg.includes("limit reached")) {
        const msg = "You have reached your free limit of receipts in this demo.";
        setErrorMessage(msg);
        onError(msg);
      } else {
        setErrorMessage(errorMsg);
        onError(errorMsg);
      }
    }
  };

  const removeFile = (index: number) => {
    setFilesWithInfo((prev) => prev.filter((_, i) => i !== index));
  };

  const formatFileSize = (bytes: number) => {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  };

  return (
    <div className="space-y-4">
      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onClick={() => fileInputRef.current?.click()}
        className={`
          border-2 border-dashed rounded-xl p-8 text-center cursor-pointer transition-colors
          ${
            isDragging
              ? "border-emerald-500 bg-emerald-50"
              : "border-slate-300 bg-white hover:border-emerald-400 hover:bg-slate-50"
          }
        `}
      >
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept="image/jpeg,image/jpg,image/png,image/webp"
          onChange={(e) => handleFileSelect(e.target.files)}
          className="hidden"
        />
        <div className="space-y-2">
          <p className="text-slate-700 font-medium">
            Drag & drop receipts here or click to select
          </p>
          <p className="text-sm text-slate-500">Supports multiple images</p>
        </div>
      </div>

      {isParsing && (
        <div className="rf-progress-container bg-white rounded-xl p-4 shadow-sm">
          <div className="rf-progress-bar-wrapper bg-slate-100 rounded-full h-2 mb-2 overflow-hidden">
            <div
              className="rf-progress-bar-fill bg-emerald-500 h-full transition-all duration-300 ease-out"
              style={{ width: `${progressStep}%` }}
            />
          </div>
          <div className="rf-progress-status text-sm text-slate-700">
            {statusMessage || "Processing your receipts..."}
          </div>
        </div>
      )}

      {errorMessage && !fileErrors.length && (
        <div className="rf-error-banner mt-4 rounded-md bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">
          {errorMessage}
        </div>
      )}

      {fileErrors.length > 0 && (
        <div className="mt-4 space-y-3">
          {fileErrors.map((error, index) => {
            const isDuplicate = error.error_message?.toLowerCase().includes("was not added") || 
                               error.error_message?.toLowerCase().includes("already processed") ||
                               false;
            const isContrastError = error.code === "image_contrast_too_low";
            return (
              <div
                key={index}
                className={`rounded-xl p-4 ${
                  isDuplicate
                    ? "bg-[#fffbe6] border border-[#facc15]"
                    : "bg-red-50 border border-red-200"
                }`}
              >
                <p
                  className={`text-sm ${
                    isDuplicate ? "text-[#854d0e]" : "text-red-700"
                  }`}
                >
                  {isDuplicate ? (
                    <>
                      <span className="font-semibold">⚠ Warning:</span>{" "}
                      {error.error_message}
                    </>
                  ) : isContrastError ? (
                    <>
                      <span className="font-semibold">⚠️</span>{" "}
                      <span className="font-medium">
                        {error.filename || "Unknown file"}:
                      </span>{" "}
                      {error.error_message}
                    </>
                  ) : (
                    <>
                      <span className="font-medium">
                        {error.filename || "Unknown file"}:
                      </span>{" "}
                      {error.error_message}
                    </>
                  )}
                </p>
              </div>
            );
          })}
        </div>
      )}

      {filesWithInfo.length > 0 && (
        <div className="bg-white rounded-xl p-4 shadow-sm">
          <h3 className="text-sm font-medium text-slate-700 mb-3">
            Selected files ({filesWithInfo.length})
          </h3>
          <div className="space-y-2 mb-4">
            {filesWithInfo.map((fileInfo, index) => (
              <div
                key={index}
                className={`p-2 rounded-lg ${
                  fileInfo.error
                    ? "bg-red-50 border border-red-200"
                    : fileInfo.isProcessing
                    ? "bg-blue-50 border border-blue-200"
                    : "bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between">
                  <div className="flex-1 min-w-0">
                    <p className="text-sm text-slate-800 truncate font-medium">
                      {fileInfo.originalFile.name}
                    </p>
                    <div className="text-xs text-slate-500 mt-1">
                      {fileInfo.isProcessing ? (
                        <span className="text-blue-600">Processing...</span>
                      ) : fileInfo.error ? (
                        <span className="text-red-700">{fileInfo.error}</span>
                      ) : fileInfo.processedImage ? (
                        <div>
                          <span className="line-through text-slate-400">
                            {formatFileSize(fileInfo.originalFile.size)}
                          </span>
                          {" → "}
                          <span className="text-emerald-600 font-medium">
                            {formatFileSize(fileInfo.processedImage.processedSize)}
                          </span>
                          <span className="text-slate-500 ml-1">
                            ({Math.round((1 - fileInfo.processedImage.processedSize / fileInfo.originalFile.size) * 100)}% smaller)
                          </span>
                        </div>
                      ) : (
                        formatFileSize(fileInfo.originalFile.size)
                      )}
                    </div>
                    {/* Per-file server error message */}
                    {fileInfo.serverError && (
                      <div className="mt-2 p-2 bg-red-50 border border-red-200 rounded text-xs">
                        <p className="text-red-700 font-medium">
                          {fileInfo.serverError.code === "image_contrast_too_low" ? (
                            <>
                              ⚠️ This photo is too faded / low-contrast for reliable reading. Please upload a clearer photo or a higher-quality scan.
                            </>
                          ) : (
                            <>
                              ⚠️ We couldn't parse this receipt. Please try again with a clearer photo.
                            </>
                          )}
                        </p>
                        {fileInfo.serverError.details?.measured_contrast !== undefined && (
                          <p className="text-red-600 mt-1 text-[10px]">
                            (Contrast: {String(fileInfo.serverError.details.measured_contrast)})
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      removeFile(index);
                    }}
                    className="ml-2 text-red-500 hover:text-red-700 text-sm font-medium"
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </div>
          <div className="mb-4 space-y-3">
            <ParseModeSelector value={parseMode} onChange={setParseMode} />
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={debugTimings}
                onChange={(e) => setDebugTimings(e.target.checked)}
                className="w-4 h-4 text-emerald-600 border-slate-300 rounded focus:ring-emerald-500"
              />
              <span className="text-sm text-slate-700">Debug timings</span>
            </label>
          </div>
          <button
            onClick={handleUpload}
            disabled={isParsing || filesWithInfo.filter((f) => !f.isProcessing && !f.error && f.processedImage !== null).length === 0}
            className="w-full bg-emerald-500 hover:bg-emerald-600 disabled:bg-emerald-300 disabled:cursor-not-allowed text-white font-medium py-2 px-4 rounded-lg transition-colors"
          >
            {isParsing ? "Uploading & Parsing..." : "Upload & Parse"}
          </button>
        </div>
      )}
    </div>
  );
}

