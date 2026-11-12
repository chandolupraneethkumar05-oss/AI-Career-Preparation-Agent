import React, { useState, useRef, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { ZoomIn, ZoomOut, RotateCcw, Printer } from 'lucide-react';
import ClassicAcademicTemplate from './templates/ClassicAcademicTemplate';
import ModernProfessionalTemplate from './templates/ModernProfessionalTemplate';
import ExecutiveMinimalTemplate from './templates/ExecutiveMinimalTemplate';
import { triggerResumePrint } from './printUtils';

const TEMPLATE_COMPONENTS = {
  classic_academic: ClassicAcademicTemplate,
  modern_professional: ModernProfessionalTemplate,
  executive_minimal: ExecutiveMinimalTemplate,
};

export default function ResumePreview({
  content = {},
  templateId = 'modern_professional',
  accentColor = '#245A45',
  draftTitle = '',
  onPrint,
}) {
  const [zoom, setZoom] = useState(1.0);
  const [portalContainer, setPortalContainer] = useState(null);
  const printAreaRef = useRef(null);

  const SelectedTemplate = TEMPLATE_COMPONENTS[templateId] || ModernProfessionalTemplate;

  // Mount a dedicated direct child of <body> for printing so flex/grid/overflow-hidden/mobile-hidden ancestors never blank the PDF
  useEffect(() => {
    if (typeof document === 'undefined' || !document.body) return;
    const el = document.createElement('div');
    el.id = 'resume-print-portal';
    el.className = 'printable-resume-container resume-page';
    el.setAttribute('aria-hidden', 'true');
    document.body.appendChild(el);
    document.body.classList.add('has-resume-print-portal');
    setPortalContainer(el);

    return () => {
      if (el.parentNode) {
        el.parentNode.removeChild(el);
      }
      if (!document.getElementById('resume-print-portal')) {
        document.body.classList.remove('has-resume-print-portal');
      }
      setPortalContainer(null);
    };
  }, []);

  const handleZoomIn = () => setZoom(z => Math.min(1.5, Math.round((z + 0.1) * 10) / 10));
  const handleZoomOut = () => setZoom(z => Math.max(0.5, Math.round((z - 0.1) * 10) / 10));
  const handleResetZoom = () => setZoom(1.0);

  const handlePrint = () => {
    if (onPrint) {
      onPrint();
      return;
    }
    triggerResumePrint(content, draftTitle);
  };

  return (
    <div className="flex flex-col h-full bg-slate-100 rounded-xl border border-slate-200 overflow-hidden shadow-inner">
      {/* Top Preview Controls Bar */}
      <div className="flex items-center justify-between px-4 py-2.5 bg-white border-b border-slate-200 text-slate-700 text-xs">
        <div className="flex items-center space-x-2 font-medium">
          <span className="inline-block w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
          <span>A4 Live Preview</span>
          <span className="text-slate-400 font-mono text-[11px]">(210 × 297 mm)</span>
        </div>

        <div className="flex items-center space-x-2">
          {/* Zoom Controls */}
          <div className="flex items-center bg-slate-100 rounded-lg p-0.5 border border-slate-200">
            <button
              onClick={handleZoomOut}
              disabled={zoom <= 0.5}
              title="Zoom Out"
              className="p-1 hover:bg-white rounded transition text-slate-600 disabled:opacity-40"
            >
              <ZoomOut size={14} />
            </button>
            <span className="px-2 font-mono text-[11px] min-w-[42px] text-center font-semibold text-slate-600">
              {Math.round(zoom * 100)}%
            </span>
            <button
              onClick={handleZoomIn}
              disabled={zoom >= 1.5}
              title="Zoom In"
              className="p-1 hover:bg-white rounded transition text-slate-600 disabled:opacity-40"
            >
              <ZoomIn size={14} />
            </button>
            <button
              onClick={handleResetZoom}
              title="Reset Zoom"
              className="p-1 hover:bg-white rounded transition text-slate-600 ml-0.5"
            >
              <RotateCcw size={13} />
            </button>
          </div>

          {/* Quick Print Button */}
          <button
            onClick={handlePrint}
            title="Export Vector PDF via Print"
            className="flex items-center space-x-1.5 px-3 py-1.5 bg-slate-800 hover:bg-slate-900 text-white font-medium rounded-lg shadow-sm transition text-xs"
          >
            <Printer size={13} />
            <span>Export PDF</span>
          </button>
        </div>
      </div>

      {/* Preview Viewport */}
      <div className="flex-1 overflow-auto p-4 sm:p-6 flex justify-center items-start print:p-0 print:m-0 print:overflow-visible">
        <div
          style={{
            ...(zoom !== 1 ? { transform: `scale(${zoom})` } : {}),
            transformOrigin: 'top center',
            transition: 'transform 0.15s ease-out',
          }}
          className="w-full max-w-[794px] print:max-w-none print:transform-none"
        >
          {/* A4 Sheet Container */}
          <div
            id="resume-print-area"
            data-resume-preview="true"
            ref={printAreaRef}
            className="w-full min-h-[1123px] bg-white rounded-lg shadow-xl border border-slate-200 relative overflow-hidden printable-resume-container print:overflow-visible print:border-none print:shadow-none print:rounded-none print:min-h-0 print:m-0 print:p-0"
          >
            <SelectedTemplate content={content} accentColor={accentColor} />
          </div>
        </div>
      </div>

      {/* Dedicated Print Portal directly under <body> so scrolled/hidden/grid ancestors never produce a blank PDF */}
      {portalContainer &&
        createPortal(
          <div className="w-full bg-white text-slate-900 printable-resume-container">
            <SelectedTemplate content={content} accentColor={accentColor} />
          </div>,
          portalContainer
        )}

      {/* Print Stylesheet */}
      <style>{`
        @media screen {
          #resume-print-portal {
            display: none !important;
          }
        }

        @media print {
          /* Standard A4 portrait paper with margin: 0 so browser headers/footers (project title, URL, date) never appear */
          @page {
            size: A4 portrait;
            margin: 0;
          }

          html,
          body {
            margin: 0 !important;
            padding: 0 !important;
            width: 100% !important;
            height: auto !important;
            min-height: 0 !important;
            overflow: visible !important;
            background: #ffffff !important;
            color: #111827 !important;
            color-scheme: light !important;
          }

          /* Hide all application chrome (Sidebar, Masthead, Editor, hidden mobile panes) cleanly */
          body.has-resume-print-portal > *:not(#resume-print-portal) {
            display: none !important;
          }

          body > #resume-print-portal {
            display: block !important;
            position: static !important;
            width: 100% !important;
            max-width: 100% !important;
            height: auto !important;
            min-height: 0 !important;
            margin: 0 !important;
            padding: 6mm 4mm !important;
            box-sizing: border-box !important;
            box-decoration-break: clone;
            -webkit-box-decoration-break: clone;
            background: #ffffff !important;
            color: #111827 !important;
            overflow: visible !important;
            -webkit-print-color-adjust: exact !important;
            print-color-adjust: exact !important;
          }

          /* Fallback when #resume-print-portal is absent (e.g., standalone HTML snapshots) */
          body:not(.has-resume-print-portal) * {
            visibility: hidden !important;
          }

          body:not(.has-resume-print-portal) #resume-print-area,
          body:not(.has-resume-print-portal) #resume-print-area * {
            visibility: visible !important;
          }

          body:not(.has-resume-print-portal) #root,
          body:not(.has-resume-print-portal) #root > div,
          body:not(.has-resume-print-portal) main,
          body:not(.has-resume-print-portal) div {
            height: auto !important;
            min-height: 0 !important;
          }

          body:not(.has-resume-print-portal) [class*="overflow-"] {
            overflow: visible !important;
          }

          body:not(.has-resume-print-portal) #resume-print-area {
            position: absolute !important;
            left: 0 !important;
            top: 0 !important;
            width: 100% !important;
            min-height: 0 !important;
            height: auto !important;
            margin: 0 !important;
            padding: 6mm 4mm !important;
            box-shadow: none !important;
            border: none !important;
            border-radius: 0 !important;
            background: #ffffff !important;
            overflow: visible !important;
            transform: none !important;
          }

          /* Allow section containers to paginate naturally across pages */
          #resume-print-portal section,
          #resume-print-area section {
            break-inside: auto !important;
            page-break-inside: auto !important;
          }

          #resume-print-portal section > div,
          #resume-print-area section > div {
            break-inside: auto !important;
            page-break-inside: auto !important;
          }

          /* Prevent awkward page-breaks inside individual section items */
          #resume-print-portal section > div > div,
          #resume-print-portal section li,
          #resume-print-area section > div > div,
          #resume-print-area section li {
            break-inside: avoid;
            page-break-inside: avoid;
          }

          #resume-print-portal h1,
          #resume-print-portal h2,
          #resume-print-portal h3,
          #resume-print-portal h4,
          #resume-print-area h1,
          #resume-print-area h2,
          #resume-print-area h3,
          #resume-print-area h4 {
            break-after: avoid !important;
            page-break-after: avoid !important;
          }
        }
      `}</style>
    </div>
  );
}
