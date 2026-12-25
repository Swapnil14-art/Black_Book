"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, downloadExport, getAnswerSheetUrl } from "@/lib/api";

type ViewId = "dashboard" | "verify" | "grid" | "co";

interface Subject {
  id: string;
  institute_name: string;
  school_name: string | null;
  programme: string;
  branch: string;
  academic_year: string;
  year_of_study: string;
  semester: string;
  subject_name: string;
  faculty_name: string;
  student_count: number;
  co_count: number;
}

interface ExamListItem {
  id: string;
  subject_id: string;
  assessment_name: string;
  total_paper_marks: number;
  status: string;
  students_entered: number;
  students_total: number;
  answer_sheet_count: number;
  last_edited_at: string | null;
}

interface AnswerSheetItem {
  id: string;
  original_filename: string;
  content_type: string;
  file_size: number;
  uploaded_at: string;
}

interface VerifyQuestion {
  id?: string;
  question_label: string;
  part_label: string;
  co_number: number;
  max_marks: number;
  display_order: number;
  co_source?: string;
}

interface GridPayload {
  exam: {
    id: string;
    status: string;
    assessment_name: string;
    total_paper_marks: number;
    last_edited_at: string | null;
    progress: { students_entered: number; students_total: number };
  };
  banner: Record<string, string>;
  questions: {
    id: string;
    question_label: string;
    part_label: string;
    co_number: number;
    max_marks: number;
    display_order: number;
  }[];
  students: {
    id: string;
    sr_no: number;
    roll_no: string;
    sap_no: string;
    full_name: string;
  }[];
  marks: Record<string, Record<string, number>>;
}

interface CoSummaryPayload {
  exam_id: string;
  status: string;
  assessment_name: string;
  banner: Record<string, string>;
  cos: { co_number: number; label: string; weightage: number }[];
  students: {
    student_id: string;
    sr_no: number;
    roll_no: string;
    sap_no: string;
    full_name: string;
    co_breakdown: Record<string, { achieved: number; weightage: number; percent: number }>;
  }[];
}

function nowTime(): string {
  return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export default function HomePage() {
  const [error, setError] = useState<string>("");
  const [notice, setNotice] = useState<string>("");

  const [view, setView] = useState<ViewId>("dashboard");
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState<string>("");
  const [exams, setExams] = useState<ExamListItem[]>([]);

  // Create Subject form
  const [newSubject, setNewSubject] = useState({
    institute_name: "SVKM's NMIMS",
    school_name: "",
    programme: "",
    branch: "",
    academic_year: "",
    year_of_study: "",
    semester: "",
    subject_name: "",
    faculty_name: "",
  });

  // Upload & Job state (staged until Submit is clicked)
  const [studentFile, setStudentFile] = useState<File | null>(null);
  const [policyFile, setPolicyFile] = useState<File | null>(null);
  const [examFile, setExamFile] = useState<File | null>(null);
  const [showReplaceSetup, setShowReplaceSetup] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [assessmentHint, setAssessmentHint] = useState("");
  const [jobMessage, setJobMessage] = useState("");

  // Verification state
  const [activeExamId, setActiveExamId] = useState<string>("");
  const [verifyFilename, setVerifyFilename] = useState("");
  const [verifyAssessment, setVerifyAssessment] = useState("");
  const [verifyTotalMarks, setVerifyTotalMarks] = useState<string>("");
  const [verifyQuestions, setVerifyQuestions] = useState<VerifyQuestion[]>([]);
  const [verifyCos, setVerifyCos] = useState<{ co_number: number; co_code: string }[]>([]);
  const [verifyRawText, setVerifyRawText] = useState("");
  const [verifyWarning, setVerifyWarning] = useState<string>("");
  const [reanalyzing, setReanalyzing] = useState(false);

  // Marks grid state
  const [grid, setGrid] = useState<GridPayload | null>(null);
  const [marksDraft, setMarksDraft] = useState<Record<string, Record<string, string>>>({});
  const [saveState, setSaveState] = useState("Saved");
  const dirtyRef = useRef<Map<string, { student_id: string; question_id: string; marks_obtained: number | null }>>(
    new Map()
  );
  const flushTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // CO Summary state
  const [coSummary, setCoSummary] = useState<CoSummaryPayload | null>(null);
  const [exporting, setExporting] = useState<string>("");

  // Answer Sheets record panel state (max 5 per exam)
  const [sheetsExamId, setSheetsExamId] = useState<string>("");
  const [sheetsExamName, setSheetsExamName] = useState<string>("");
  const [answerSheets, setAnswerSheets] = useState<AnswerSheetItem[]>([]);
  const [uploadingSheet, setUploadingSheet] = useState(false);

  const loadSubjects = useCallback(async () => {
    const list = await apiFetch<Subject[]>("/api/subjects");
    setSubjects(list);
    if (list.length > 0 && !selectedSubjectId) {
      setSelectedSubjectId(list[0].id);
    }
  }, [selectedSubjectId]);

  const loadExams = useCallback(async (subjectId: string) => {
    if (!subjectId) {
      setExams([]);
      return;
    }
    const list = await apiFetch<ExamListItem[]>(`/api/subjects/${subjectId}/exams`);
    setExams(list);
  }, []);

  useEffect(() => {
    loadSubjects().catch((e) => setError(e instanceof Error ? e.message : "Backend offline"));
  }, [loadSubjects]);

  useEffect(() => {
    if (selectedSubjectId) {
      loadExams(selectedSubjectId).catch((e) => setError(e.message));
    }
  }, [selectedSubjectId, loadExams]);

  const handleCreateSubject = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNotice("");
    try {
      const created = await apiFetch<Subject>("/api/subjects", {
        method: "POST",
        body: JSON.stringify(newSubject),
      });
      setSubjects((prev) => [created, ...prev]);
      setSelectedSubjectId(created.id);
      setNotice(`Created subject: ${created.subject_name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create subject");
    }
  };

  const pollJob = async (jobId: string, onDone: () => Promise<void>) => {
    setJobMessage(`Job ${jobId.slice(0, 8)} queued...`);
    for (let i = 0; i < 60; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      const status = await apiFetch<{
        status: string;
        extraction_method: string | null;
        pages_ocr_fallback: number | null;
        error_message: string | null;
      }>(`/api/jobs/${jobId}`);
      if (status.status === "completed") {
        setJobMessage(
          `Completed via ${status.extraction_method ?? "parser"} (OCR fallback pages: ${status.pages_ocr_fallback ?? 0})`
        );
        await onDone();
        return;
      }
      if (status.status === "failed") {
        setJobMessage("");
        throw new Error(status.error_message || "Background job failed");
      }
      setJobMessage(`Processing (${status.status})...`);
    }
    throw new Error("Job timed out while polling.");
  };

  const uploadOne = async (
    kind: "students" | "policy" | "exam",
    file: File
  ): Promise<{ exam_id?: string }> => {
    const fd = new FormData();
    fd.append("file", file);
    if (kind === "exam" && assessmentHint.trim()) {
      fd.append("assessment_name", assessmentHint.trim());
    }
    const route =
      kind === "students"
        ? `/api/subjects/${selectedSubjectId}/students/upload`
        : kind === "policy"
          ? `/api/subjects/${selectedSubjectId}/course-policy/upload`
          : `/api/subjects/${selectedSubjectId}/exams/upload`;

    const accepted = await apiFetch<{ job_id: string; exam_id?: string }>(route, {
      method: "POST",
      body: fd,
    });
    await pollJob(accepted.job_id, async () => {
      await loadSubjects();
      await loadExams(selectedSubjectId);
    });
    return { exam_id: accepted.exam_id };
  };

  const handleSubmitPipeline = async () => {
    if (!selectedSubjectId) return;
    if (!studentFile && !policyFile && !examFile) {
      setError("Please select at least one file before submitting.");
      return;
    }
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      if (studentFile) {
        setJobMessage("Step 1/3: Processing Student List...");
        await uploadOne("students", studentFile);
        setStudentFile(null);
      }
      if (policyFile) {
        setJobMessage("Step 2/3: Processing Course Policy & extracting COs...");
        await uploadOne("policy", policyFile);
        setPolicyFile(null);
      }
      let createdExamId: string | undefined;
      if (examFile) {
        setJobMessage("Step 3/3: Processing Question Paper & linking COs...");
        const res = await uploadOne("exam", examFile);
        createdExamId = res.exam_id;
        setExamFile(null);
      }
      await loadSubjects();
      await loadExams(selectedSubjectId);
      setJobMessage("");
      if (createdExamId) {
        setNotice("All steps passed! Verify Question–CO mapping below to unlock the marks entry sheet.");
        await openVerification(createdExamId);
      } else {
        setNotice("Uploaded files processed successfully.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Pipeline failed");
    } finally {
      setSubmitting(false);
    }
  };

  const openAnswerSheets = async (examId: string, name: string) => {
    if (sheetsExamId === examId) {
      setSheetsExamId("");
      setAnswerSheets([]);
      return;
    }
    setError("");
    try {
      const data = await apiFetch<{ items: AnswerSheetItem[] }>(
        `/api/exams/${examId}/answer-sheets`
      );
      setSheetsExamId(examId);
      setSheetsExamName(name);
      setAnswerSheets(data.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load answer sheets");
    }
  };

  const handleUploadAnswerSheet = async (file: File | undefined) => {
    if (!file || !sheetsExamId) return;
    setError("");
    setNotice("");
    setUploadingSheet(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      await apiFetch<AnswerSheetItem>(`/api/exams/${sheetsExamId}/answer-sheets`, {
        method: "POST",
        body: fd,
      });
      const data = await apiFetch<{ items: AnswerSheetItem[] }>(
        `/api/exams/${sheetsExamId}/answer-sheets`
      );
      setAnswerSheets(data.items);
      await loadExams(selectedSubjectId);
      setNotice(`Uploaded answer sheet: ${file.name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload answer sheet");
    } finally {
      setUploadingSheet(false);
    }
  };

  const handleDeleteAnswerSheet = async (sheetId: string, filename: string) => {
    if (!sheetsExamId) return;
    if (!window.confirm(`Delete answer sheet "${filename}"?`)) return;
    setError("");
    try {
      await apiFetch(`/api/exams/${sheetsExamId}/answer-sheets/${sheetId}`, {
        method: "DELETE",
      });
      setAnswerSheets((prev) => prev.filter((s) => s.id !== sheetId));
      await loadExams(selectedSubjectId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete answer sheet");
    }
  };

  const handleDeleteExam = async (examId: string, name: string) => {
    if (!window.confirm(`Delete "${name}" and all its marks? This cannot be undone.`)) return;
    setError("");
    setNotice("");
    try {
      await apiFetch(`/api/exams/${examId}`, { method: "DELETE" });
      if (activeExamId === examId) {
        setActiveExamId("");
        setGrid(null);
        setCoSummary(null);
      }
      await loadExams(selectedSubjectId);
      setNotice(`Deleted exam: ${name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete exam");
    }
  };

  const openVerification = async (examId: string) => {
    setError("");
    setNotice("");
    try {
      const data = await apiFetch<{
        exam_id: string;
        question_paper_filename?: string;
        assessment_name: string;
        total_paper_marks: number | null;
        warning?: string | null;
        available_cos: { co_number: number; co_code: string }[];
        questions: VerifyQuestion[];
        raw_extracted_text: string;
      }>(`/api/exams/${examId}/verification`);
      setActiveExamId(examId);
      setVerifyFilename(data.question_paper_filename ?? "");
      setVerifyAssessment(data.assessment_name ?? "");
      setVerifyTotalMarks(
        data.total_paper_marks !== null && data.total_paper_marks !== undefined
          ? String(data.total_paper_marks)
          : ""
      );
      setVerifyQuestions(data.questions);
      setVerifyCos(data.available_cos);
      setVerifyRawText(data.raw_extracted_text);
      setVerifyWarning(data.warning ?? "");
      setView("verify");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load verification");
    }
  };

  const reanalyzeCoMapping = async () => {
    if (!activeExamId) return;
    setError("");
    setNotice("");
    setVerifyWarning("");
    setReanalyzing(true);
    try {
      const data = await apiFetch<{
        question_paper_filename?: string;
        assessment_name: string;
        total_paper_marks: number | null;
        warning?: string | null;
        available_cos: { co_number: number; co_code: string }[];
        questions: VerifyQuestion[];
        raw_extracted_text: string;
      }>(`/api/exams/${activeExamId}/reanalyze-co`, {
        method: "POST",
      });
      setVerifyFilename(data.question_paper_filename ?? "");
      setVerifyAssessment(data.assessment_name ?? "");
      setVerifyTotalMarks(
        data.total_paper_marks !== null && data.total_paper_marks !== undefined
          ? String(data.total_paper_marks)
          : ""
      );
      setVerifyQuestions(data.questions);
      setVerifyCos(data.available_cos);
      setVerifyRawText(data.raw_extracted_text);
      if (data.questions.length === 0) {
        setVerifyWarning(
          data.warning ||
            "0 question parts detected. Confirm you uploaded a Question Paper (not a Course Policy)."
        );
      } else {
        setNotice(`Re-analyzed CO mapping: ${data.questions.length} question parts detected.`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to re-analyze CO mapping");
    } finally {
      setReanalyzing(false);
    }
  };

  const confirmVerification = async () => {
    if (!activeExamId) return;
    const totalNum = Number(verifyTotalMarks);
    if (!verifyAssessment.trim()) {
      setError("Enter an Assessment Name before unlocking the marks sheet.");
      return;
    }
    if (!totalNum || totalNum <= 0) {
      setError("Enter a valid Total Paper Marks value (> 0).");
      return;
    }
    if (verifyQuestions.length === 0) {
      setError("Add or extract at least 1 question before unlocking the marks sheet.");
      return;
    }
    setError("");
    try {
      await apiFetch(`/api/exams/${activeExamId}/verification`, {
        method: "PUT",
        body: JSON.stringify({
          assessment_name: verifyAssessment.trim(),
          total_paper_marks: totalNum,
          confirm_and_unlock: true,
          has_optional_questions:
            verifyQuestions.reduce((s, q) => s + Number(q.max_marks || 0), 0) > totalNum,
          questions: verifyQuestions.map((q, i) => ({
            ...q,
            display_order: i + 1,
          })),
        }),
      });
      await loadExams(selectedSubjectId);
      await openGrid(activeExamId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save verification");
    }
  };

  const openGrid = async (examId: string) => {
    setError("");
    try {
      const data = await apiFetch<GridPayload>(`/api/exams/${examId}/grid`);
      setActiveExamId(examId);
      setGrid(data);
      const draft: Record<string, Record<string, string>> = {};
      for (const s of data.students) {
        draft[s.id] = {};
        for (const [qId, val] of Object.entries(data.marks[s.id] ?? {})) {
          draft[s.id][qId] = String(val);
        }
      }
      setMarksDraft(draft);
      setSaveState(data.exam.last_edited_at ? "Saved" : "Ready");
      dirtyRef.current.clear();
      setView("grid");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to open marks grid");
    }
  };

  const flushDirty = useCallback(async () => {
    if (!activeExamId || dirtyRef.current.size === 0) return;
    const updates = Array.from(dirtyRef.current.values());
    dirtyRef.current.clear();
    setSaveState("Saving...");
    try {
      const res = await apiFetch<{
        progress: { students_entered: number; students_total: number };
      }>(`/api/exams/${activeExamId}/marks`, {
        method: "PATCH",
        body: JSON.stringify({ updates }),
      });
      setSaveState(`Saved at ${nowTime()}`);
      setGrid((prev) =>
        prev
          ? { ...prev, exam: { ...prev.exam, progress: res.progress } }
          : prev
      );
    } catch (err) {
      setSaveState("Save failed");
      setError(err instanceof Error ? err.message : "Auto-save failed");
    }
  }, [activeExamId]);

  const handleCellChange = (studentId: string, questionId: string, maxMarks: number, raw: string) => {
    setMarksDraft((prev) => ({
      ...prev,
      [studentId]: { ...(prev[studentId] ?? {}), [questionId]: raw },
    }));

    const trimmed = raw.trim();
    if (trimmed !== "") {
      const num = Number(trimmed);
      if (Number.isNaN(num) || num < 0 || num > maxMarks) {
        setSaveState("Invalid cell value");
        return;
      }
      dirtyRef.current.set(`${studentId}:${questionId}`, {
        student_id: studentId,
        question_id: questionId,
        marks_obtained: num,
      });
    } else {
      dirtyRef.current.set(`${studentId}:${questionId}`, {
        student_id: studentId,
        question_id: questionId,
        marks_obtained: null,
      });
    }

    setSaveState("Unsaved changes...");
    if (flushTimerRef.current) clearTimeout(flushTimerRef.current);
    if (dirtyRef.current.size >= 10) {
      void flushDirty();
    } else {
      flushTimerRef.current = setTimeout(() => void flushDirty(), 600);
    }
  };

  const openCoSummary = async (examId: string) => {
    setError("");
    try {
      await flushDirty();
      const data = await apiFetch<CoSummaryPayload>(`/api/exams/${examId}/co-summary`);
      setActiveExamId(examId);
      setCoSummary(data);
      setView("co");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load CO attainment");
    }
  };

  const handleExport = async (format: "xlsx" | "pdf", type: "co_attainment" | "raw_marks") => {
    if (!activeExamId) return;
    setError("");
    setExporting(`${format}-${type}`);
    try {
      await flushDirty();
      await downloadExport(activeExamId, format, type);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Export failed");
    } finally {
      setExporting("");
    }
  };

  const selectedSubject = subjects.find((s) => s.id === selectedSubjectId) ?? null;
  const setupComplete = Boolean(
    selectedSubject && selectedSubject.student_count > 0 && selectedSubject.co_count > 0
  );

  const verifySum = verifyQuestions.reduce((s, q) => s + Number(q.max_marks || 0), 0);

  return (
    <div className="container">
      <div className="topbar">
        <div>
          <h1>CO-PO Marks Entry Sheet Generator</h1>
          <div className="subtitle">SVKM&apos;s NMIMS Faculty Workspace</div>
        </div>
        <div className="badges">
          {view === "grid" && <span className="badge badge-ok">{saveState}</span>}
          <button className="btn btn-secondary" onClick={() => setView("dashboard")}>
            Dashboard
          </button>
        </div>
      </div>

      {error && <div className="card" style={{ borderColor: "#dc2626", background: "#fee2e2" }}>{error}</div>}
      {notice && <div className="card" style={{ borderColor: "#16a34a", background: "#dcfce7" }}>{notice}</div>}
      {jobMessage && <div className="card" style={{ borderColor: "#2563eb", background: "#eff6ff" }}>{jobMessage}</div>}

      {view === "dashboard" && (
        <>
          <div className="card">
            <h2>Create Subject</h2>
            <form onSubmit={handleCreateSubject} style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 8 }}>
              <input className="verify-input" style={{ width: "100%", textAlign: "left" }} placeholder="Institute Name" value={newSubject.institute_name} onChange={(e) => setNewSubject({ ...newSubject, institute_name: e.target.value })} required />
              <input className="verify-input" style={{ width: "100%", textAlign: "left" }} placeholder="School Name" value={newSubject.school_name} onChange={(e) => setNewSubject({ ...newSubject, school_name: e.target.value })} />
              <input className="verify-input" style={{ width: "100%", textAlign: "left" }} placeholder="Programme (e.g. B.Tech.)" value={newSubject.programme} onChange={(e) => setNewSubject({ ...newSubject, programme: e.target.value })} required />
              <input className="verify-input" style={{ width: "100%", textAlign: "left" }} placeholder="Branch" value={newSubject.branch} onChange={(e) => setNewSubject({ ...newSubject, branch: e.target.value })} required />
              <input className="verify-input" style={{ width: "100%", textAlign: "left" }} placeholder="Year (e.g. Third Year)" value={newSubject.year_of_study} onChange={(e) => setNewSubject({ ...newSubject, year_of_study: e.target.value })} required />
              <input className="verify-input" style={{ width: "100%", textAlign: "left" }} placeholder="Semester (e.g. Sem V)" value={newSubject.semester} onChange={(e) => setNewSubject({ ...newSubject, semester: e.target.value })} required />
              <input className="verify-input" style={{ width: "100%", textAlign: "left" }} placeholder="Academic Year (2026-27)" value={newSubject.academic_year} onChange={(e) => setNewSubject({ ...newSubject, academic_year: e.target.value })} required />
              <input className="verify-input" style={{ width: "100%", textAlign: "left" }} placeholder="Subject Name" value={newSubject.subject_name} onChange={(e) => setNewSubject({ ...newSubject, subject_name: e.target.value })} required />
              <input className="verify-input" style={{ width: "100%", textAlign: "left" }} placeholder="Faculty Name" value={newSubject.faculty_name} onChange={(e) => setNewSubject({ ...newSubject, faculty_name: e.target.value })} required />
              <button className="btn" type="submit">+ Create Subject</button>
            </form>
          </div>

          <div className="card">
            <h2>Select Subject &amp; Upload Documents</h2>
            {subjects.length === 0 ? (
              <p className="note">No subjects yet. Create one above to begin Phase 1 Course Setup.</p>
            ) : (
              <>
                <div className="row-actions">
                  <select
                    className="verify-input"
                    style={{ width: 320, textAlign: "left" }}
                    value={selectedSubjectId}
                    onChange={(e) => {
                      setSelectedSubjectId(e.target.value);
                      setShowReplaceSetup(false);
                    }}
                  >
                    {subjects.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.subject_name} — {s.semester} ({s.student_count} students, {s.co_count} COs)
                      </option>
                    ))}
                  </select>
                  {setupComplete && (
                    <span className="badge badge-ok">
                      🔒 Course Setup Locked ({selectedSubject?.student_count} students, {selectedSubject?.co_count} COs saved)
                    </span>
                  )}
                  {setupComplete && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      style={{ padding: "4px 10px", fontSize: 12 }}
                      onClick={() => setShowReplaceSetup((v) => !v)}
                    >
                      {showReplaceSetup ? "🔒 Lock Setup Again" : "🔓 Unlock & Re-upload Setup"}
                    </button>
                  )}
                </div>

                {(!setupComplete || showReplaceSetup) && (
                  <div className="upload-grid" style={{ marginBottom: 12 }}>
                    <div className="upload-box">
                      <label>Phase 1: Student List (.xlsx / .csv) {selectedSubject && selectedSubject.student_count > 0 ? "✓" : ""}</label>
                      <input type="file" accept=".xlsx,.xls,.csv" disabled={submitting} onChange={(e) => setStudentFile(e.target.files?.[0] ?? null)} />
                      <small>{studentFile ? `Selected: ${studentFile.name}` : selectedSubject && selectedSubject.student_count > 0 ? `${selectedSubject.student_count} students already saved (upload only once)` : "Upload once per subject"}</small>
                    </div>
                    <div className="upload-box">
                      <label>Phase 1: Course Policy (.pdf / .docx) {selectedSubject && selectedSubject.co_count > 0 ? "✓" : ""}</label>
                      <input type="file" accept=".pdf,.docx" disabled={submitting} onChange={(e) => setPolicyFile(e.target.files?.[0] ?? null)} />
                      <small>{policyFile ? `Selected: ${policyFile.name}` : selectedSubject && selectedSubject.co_count > 0 ? `${selectedSubject.co_count} COs already saved (upload only once)` : "Upload once per subject"}</small>
                    </div>
                  </div>
                )}

                {setupComplete && (
                  <div className="upload-box" style={{ maxWidth: 520 }}>
                    <label>Phase 2: Upload Question Paper (.pdf / .docx)</label>
                    <input
                      className="verify-input"
                      style={{ width: "100%", textAlign: "left", marginBottom: 6 }}
                      placeholder="Assessment name (optional, e.g. Mid Term Test-I)"
                      value={assessmentHint}
                      disabled={submitting}
                      onChange={(e) => setAssessmentHint(e.target.value)}
                    />
                    <input type="file" accept=".pdf,.docx" disabled={submitting} onChange={(e) => setExamFile(e.target.files?.[0] ?? null)} />
                    <small>{examFile ? `Selected: ${examFile.name}` : "Reuses your saved students & COs — just upload the Question Paper"}</small>
                  </div>
                )}

                <div style={{ marginTop: 14, display: "flex", gap: 10, alignItems: "center" }}>
                  <button
                    className="btn"
                    disabled={submitting || (!studentFile && !policyFile && !examFile)}
                    onClick={() => void handleSubmitPipeline()}
                  >
                    {submitting
                      ? "Processing..."
                      : setupComplete
                        ? "Upload Question Paper & Create Mapping →"
                        : "Submit & Complete Setup →"}
                  </button>
                  <span className="note" style={{ marginTop: 0 }}>
                    Marks entry sheet unlocks only after all steps pass and Question–CO mapping is verified.
                  </span>
                </div>
              </>
            )}
          </div>

          {selectedSubjectId && (
            <div className="card">
              <h2>Exams &amp; Drafts</h2>
              {exams.length === 0 ? (
                <p className="note">No exams uploaded for this subject yet.</p>
              ) : (
                <div className="table-wrap">
                  <table className="sheet">
                    <thead>
                      <tr>
                        <th className="fixed-head">Assessment</th>
                        <th className="fixed-head">Status</th>
                        <th className="fixed-head">Progress</th>
                        <th className="fixed-head">Last Edited</th>
                        <th className="fixed-head">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {exams.map((ex) => (
                        <tr key={ex.id}>
                          <td className="left">{ex.assessment_name}</td>
                          <td>{ex.status}</td>
                          <td>{ex.students_entered}/{ex.students_total} students</td>
                          <td>{ex.last_edited_at ? new Date(ex.last_edited_at).toLocaleString() : "—"}</td>
                          <td>
                            <div style={{ display: "flex", gap: 6, justifyContent: "center", alignItems: "center" }}>
                              {ex.status === "pending_verification" ? (
                                <button className="btn" onClick={() => void openVerification(ex.id)}>
                                  Verify Mapping
                                </button>
                              ) : ex.status === "draft" || ex.status === "completed" ? (
                                <>
                                  <button className="btn" onClick={() => void openGrid(ex.id)}>
                                    Resume Draft
                                  </button>
                                  <button className="btn btn-secondary" onClick={() => void openCoSummary(ex.id)}>
                                    CO Attainment
                                  </button>
                                </>
                              ) : (
                                <span className={`badge ${ex.status === "failed" ? "badge-err" : "badge-warn"}`}>
                                  {ex.status === "failed" ? "Failed" : "Processing..."}
                                </span>
                              )}
                              <button
                                className="btn btn-secondary"
                                onClick={() => void openAnswerSheets(ex.id, ex.assessment_name)}
                              >
                                Answer Sheets ({ex.answer_sheet_count ?? 0}/5)
                              </button>
                              <button
                                className="btn btn-secondary"
                                style={{ borderColor: "#dc2626", color: "#991b1b" }}
                                onClick={() => void handleDeleteExam(ex.id, ex.assessment_name)}
                              >
                                Delete
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {sheetsExamId && (
                <div
                  style={{
                    marginTop: 14,
                    padding: 14,
                    border: "1px solid #cbd5e1",
                    borderRadius: 6,
                    background: "#f8fafc",
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: 8,
                      marginBottom: 10,
                    }}
                  >
                    <div>
                      <strong>Answer Sheets — {sheetsExamName}</strong>{" "}
                      <span className={`badge ${answerSheets.length >= 5 ? "badge-warn" : "badge-ok"}`}>
                        {answerSheets.length}/5 uploaded
                      </span>
                    </div>
                    <button
                      className="btn btn-secondary"
                      style={{ padding: "4px 10px", fontSize: 12 }}
                      onClick={() => {
                        setSheetsExamId("");
                        setAnswerSheets([]);
                      }}
                    >
                      Close
                    </button>
                  </div>

                  <div className="row-actions" style={{ marginBottom: 10 }}>
                    <input
                      type="file"
                      accept=".pdf,.doc,.docx"
                      disabled={uploadingSheet || answerSheets.length >= 5}
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        e.target.value = "";
                        void handleUploadAnswerSheet(f);
                      }}
                    />
                    <span className="note" style={{ marginTop: 0 }}>
                      {answerSheets.length >= 5
                        ? "Maximum 5 files reached. Delete one to upload another."
                        : uploadingSheet
                          ? "Uploading..."
                          : "Accepts PDF or Word (.pdf, .doc, .docx) — max 5 files per exam."}
                    </span>
                  </div>

                  {answerSheets.length === 0 ? (
                    <p className="note" style={{ marginTop: 4 }}>No answer sheets uploaded yet.</p>
                  ) : (
                    <div className="table-wrap">
                      <table className="sheet">
                        <thead>
                          <tr>
                            <th className="fixed-head">#</th>
                            <th className="fixed-head">File Name</th>
                            <th className="fixed-head">Size</th>
                            <th className="fixed-head">Uploaded</th>
                            <th className="fixed-head">Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {answerSheets.map((sh, i) => (
                            <tr key={sh.id}>
                              <td>{i + 1}</td>
                              <td className="left">{sh.original_filename}</td>
                              <td>{(sh.file_size / 1024).toFixed(1)} KB</td>
                              <td>{new Date(sh.uploaded_at).toLocaleString()}</td>
                              <td>
                                <div style={{ display: "flex", gap: 6, justifyContent: "center" }}>
                                  <a
                                    className="btn btn-secondary"
                                    style={{ padding: "3px 10px", fontSize: 12, textDecoration: "none" }}
                                    href={getAnswerSheetUrl(sheetsExamId, sh.id, false)}
                                    target="_blank"
                                    rel="noreferrer"
                                  >
                                    View
                                  </a>
                                  <a
                                    className="btn"
                                    style={{ padding: "3px 10px", fontSize: 12, textDecoration: "none" }}
                                    href={getAnswerSheetUrl(sheetsExamId, sh.id, true)}
                                  >
                                    Download
                                  </a>
                                  <button
                                    className="btn btn-secondary"
                                    style={{ padding: "3px 10px", fontSize: 12, borderColor: "#dc2626", color: "#991b1b" }}
                                    onClick={() => void handleDeleteAnswerSheet(sh.id, sh.original_filename)}
                                  >
                                    Delete
                                  </button>
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </>
      )}

      {view === "verify" && (
        <div className="card">
          <h2>Verify Extracted Question–CO Mapping</h2>
          {(verifyWarning || verifyQuestions.length === 0) && (
            <div
              className="card"
              style={{
                borderColor: verifyWarning.toLowerCase().includes("course policy") ? "#dc2626" : "#d97706",
                background: verifyWarning.toLowerCase().includes("course policy") ? "#fee2e2" : "#fef9c3",
                color: verifyWarning.toLowerCase().includes("course policy") ? "#991b1b" : "#854d0e",
                fontWeight: 600,
              }}
            >
              {verifyWarning || "0 question parts detected. Inspect the Question Paper text below or upload the correct Question Paper."}
            </div>
          )}
          <div className="row-actions">
            <input
              className="verify-input"
              style={{ width: 220, textAlign: "left" }}
              placeholder="Not detected"
              value={verifyAssessment}
              onChange={(e) => setVerifyAssessment(e.target.value)}
            />
            <input
              type="number"
              className="verify-input"
              placeholder="Max"
              value={verifyTotalMarks}
              onChange={(e) => setVerifyTotalMarks(e.target.value)}
            />
            <span
              className={`badge ${
                verifyQuestions.length > 0 && Number(verifyTotalMarks) > 0 && verifySum === Number(verifyTotalMarks)
                  ? "badge-ok"
                  : "badge-warn"
              }`}
            >
              Sum: {verifySum} / {verifyTotalMarks || "—"}
            </span>
            <button
              className="btn btn-secondary"
              onClick={() =>
                setVerifyQuestions((prev) => [
                  ...prev,
                  {
                    question_label: `Q.${prev.length + 1}`,
                    part_label: "(a)",
                    co_number: verifyCos[0]?.co_number ?? 1,
                    max_marks: 5,
                    display_order: prev.length + 1,
                  },
                ])
              }
            >
              + Add Row
            </button>
            <button
              className="btn btn-secondary"
              disabled={reanalyzing}
              onClick={() => void reanalyzeCoMapping()}
            >
              {reanalyzing ? "Re-analyzing COs..." : "↻ Re-analyze CO Mapping"}
            </button>
            <button className="btn" disabled={reanalyzing} onClick={() => void confirmVerification()}>
              Confirm &amp; Unlock Marks Sheet →
            </button>
          </div>
          <div className="table-wrap">
            <table className="sheet">
              <thead>
                <tr>
                  <th className="yellow">Question</th>
                  <th className="yellow">Part</th>
                  <th className="yellow">CO</th>
                  <th className="yellow">Total Marks</th>
                  <th className="fixed-head">Source</th>
                  <th className="fixed-head">Remove</th>
                </tr>
              </thead>
              <tbody>
                {verifyQuestions.map((q, idx) => (
                  <tr key={idx}>
                    <td>
                      <input className="verify-input" value={q.question_label} onChange={(e) => setVerifyQuestions((p) => p.map((item, i) => (i === idx ? { ...item, question_label: e.target.value } : item)))} />
                    </td>
                    <td>
                      <input className="verify-input" value={q.part_label} onChange={(e) => setVerifyQuestions((p) => p.map((item, i) => (i === idx ? { ...item, part_label: e.target.value } : item)))} />
                    </td>
                    <td>
                      <select className="verify-input" value={q.co_number} onChange={(e) => setVerifyQuestions((p) => p.map((item, i) => (i === idx ? { ...item, co_number: Number(e.target.value) } : item)))}>
                        {(verifyCos.length ? verifyCos : [{ co_number: 1, co_code: "CO1" }]).map((c) => (
                          <option key={c.co_number} value={c.co_number}>{c.co_code}</option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <input type="number" step="0.5" min="0.5" className="verify-input" value={q.max_marks} onChange={(e) => setVerifyQuestions((p) => p.map((item, i) => (i === idx ? { ...item, max_marks: Number(e.target.value) } : item)))} />
                    </td>
                    <td>{q.co_source ?? "manual"}</td>
                    <td>
                      <button className="btn btn-secondary" onClick={() => setVerifyQuestions((p) => p.filter((_, i) => i !== idx))}>
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {verifyRawText && (
            <details style={{ marginTop: 12 }} open={verifyQuestions.length === 0}>
              <summary style={{ cursor: "pointer", fontWeight: 600 }}>
                Inspect Extracted Question Paper Text{verifyFilename ? `: ${verifyFilename}` : ""} (Verify this is your Question Paper, not Course Policy)
              </summary>
              <pre style={{ whiteSpace: "pre-wrap", fontSize: 11, background: "#f9fafb", padding: 10, border: "1px solid #d1d5db", maxHeight: 260, overflow: "auto" }}>
                {verifyRawText}
              </pre>
            </details>
          )}
        </div>
      )}

      {view === "grid" && grid && (
        <div className="card">
          <div className="row-actions">
            <span className="badge">
              {grid.exam.progress.students_entered}/{grid.exam.progress.students_total} students entered
            </span>
            <button className="btn" onClick={() => void openCoSummary(grid.exam.id)}>
              View CO Attainment Sheet →
            </button>
            <button className="btn btn-secondary" disabled={!!exporting} onClick={() => void handleExport("xlsx", "raw_marks")}>
              Export Raw Marks (.xlsx)
            </button>
          </div>
          <div className="nmims-banner">
            <div className="inst">{grid.banner.institute_name}</div>
            <div className="school">{grid.banner.school_name}</div>
            <div className="meta">
              <span><strong>Programme:</strong> {grid.banner.programme}</span>
              <span><strong>Branch:</strong> {grid.banner.branch}</span>
              <span><strong>Year:</strong> {grid.banner.year}</span>
              <span><strong>Semester:</strong> {grid.banner.semester}</span>
              <span><strong>Academic Year:</strong> {grid.banner.academic_year}</span>
            </div>
            <div className="meta">
              <span><strong>Assessment:</strong> {grid.exam.assessment_name}</span>
              <span><strong>Subject:</strong> {grid.banner.subject_name}</span>
              <span><strong>Faculty:</strong> {grid.banner.faculty_name}</span>
            </div>
          </div>
          <div className="table-wrap">
            <table className="sheet">
              <thead>
                <tr>
                  <th className="fixed-head" rowSpan={4}>Sr. No.</th>
                  <th className="fixed-head" rowSpan={4}>Roll No.</th>
                  <th className="fixed-head" rowSpan={4}>Sap No.</th>
                  <th className="fixed-head" rowSpan={4}>Name of Student</th>
                  <th className="fixed-head" rowSpan={3}>Max Marks</th>
                  {grid.questions.map((q) => (
                    <th className="yellow" key={`q-${q.id}`}>{q.question_label}</th>
                  ))}
                  <th className="yellow">Question</th>
                </tr>
                <tr>
                  {grid.questions.map((q) => (
                    <th className="yellow" key={`p-${q.id}`}>{q.part_label}</th>
                  ))}
                  <th className="yellow">Part</th>
                </tr>
                <tr>
                  {grid.questions.map((q) => (
                    <th className="yellow" key={`c-${q.id}`}>{q.co_number}</th>
                  ))}
                  <th className="yellow">CO</th>
                </tr>
                <tr>
                  <th className="fixed-head">{grid.exam.total_paper_marks}</th>
                  {grid.questions.map((q) => (
                    <th className="yellow" key={`m-${q.id}`}>{q.max_marks}</th>
                  ))}
                  <th className="yellow">Total Marks</th>
                </tr>
              </thead>
              <tbody>
                {grid.students.map((s, rIdx) => {
                  const rowObj = marksDraft[s.id] ?? {};
                  let hasAny = false;
                  let rowSum = 0;
                  for (const q of grid.questions) {
                    const v = (rowObj[q.id] ?? "").trim();
                    if (v !== "") {
                      const n = Number(v);
                      if (!Number.isNaN(n) && n >= 0 && n <= q.max_marks) {
                        hasAny = true;
                        rowSum += n;
                      }
                    }
                  }
                  const roundedSum = Math.round((rowSum + Number.EPSILON) * 100) / 100;
                  const exceedsMax = hasAny && roundedSum > grid.exam.total_paper_marks;
                  return (
                    <tr key={s.id}>
                      <td>{s.sr_no}</td>
                      <td>{s.roll_no}</td>
                      <td>{s.sap_no}</td>
                      <td className="left">{s.full_name}</td>
                      <td>{grid.exam.total_paper_marks}</td>
                      {grid.questions.map((q, cIdx) => {
                        const val = rowObj[q.id] ?? "";
                        const num = Number(val);
                        const invalid = val.trim() !== "" && (Number.isNaN(num) || num < 0 || num > q.max_marks);
                        return (
                          <td key={q.id} style={{ padding: 0 }}>
                            <input
                              id={`cell-${rIdx}-${cIdx}`}
                              className={`cell-input ${invalid ? "invalid" : ""}`}
                              value={val}
                              onChange={(e) => handleCellChange(s.id, q.id, q.max_marks, e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter") {
                                  e.preventDefault();
                                  document.getElementById(`cell-${e.shiftKey ? rIdx - 1 : rIdx + 1}-${cIdx}`)?.focus();
                                }
                              }}
                            />
                          </td>
                        );
                      })}
                      <td
                        style={{
                          fontWeight: 700,
                          background: exceedsMax ? "#fee2e2" : hasAny ? "#f3f4f6" : "#ffffff",
                          color: exceedsMax ? "#991b1b" : "#111827",
                        }}
                        title={
                          exceedsMax
                            ? `Total (${roundedSum}) exceeds Max Paper Marks (${grid.exam.total_paper_marks})`
                            : "Total marks obtained"
                        }
                      >
                        {hasAny ? roundedSum : ""}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {view === "co" && coSummary && (
        <div className="card">
          <div className="row-actions">
            <button className="btn btn-secondary" onClick={() => void openGrid(coSummary.exam_id)}>
              ← Back to Marks Grid
            </button>
            <button className="btn" disabled={!!exporting} onClick={() => void handleExport("xlsx", "co_attainment")}>
              {exporting === "xlsx-co_attainment" ? "Generating..." : "Download Excel (.xlsx)"}
            </button>
            <button className="btn btn-secondary" disabled={!!exporting} onClick={() => void handleExport("pdf", "co_attainment")}>
              {exporting === "pdf-co_attainment" ? "Generating..." : "Download PDF (.pdf)"}
            </button>
          </div>
          <div className="nmims-banner">
            <div className="inst">{coSummary.banner.institute_name}</div>
            <div className="school">{coSummary.banner.school_name}</div>
            <div className="meta">
              <span><strong>Programme:</strong> {coSummary.banner.programme}</span>
              <span><strong>Branch:</strong> {coSummary.banner.branch}</span>
              <span><strong>Year:</strong> {coSummary.banner.year}</span>
              <span><strong>Semester:</strong> {coSummary.banner.semester}</span>
              <span><strong>Academic Year:</strong> {coSummary.banner.academic_year}</span>
            </div>
            <div className="meta">
              <span><strong>{coSummary.assessment_name}</strong></span>
              <span><strong>Subject:</strong> {coSummary.banner.subject_name}</span>
              <span><strong>Name of the Faculty:</strong> {coSummary.banner.faculty_name}</span>
            </div>
          </div>
          <div className="table-wrap">
            <table className="sheet">
              <thead>
                <tr>
                  <th className="fixed-head" rowSpan={2}>Sr. No.</th>
                  <th className="fixed-head" rowSpan={2}>Roll No.</th>
                  <th className="fixed-head" rowSpan={2}>Sap No.</th>
                  <th className="fixed-head" rowSpan={2}>Name of Student</th>
                  {coSummary.cos.map((c) => (
                    <React.Fragment key={c.label}>
                      <th className="fixed-head" rowSpan={2}>CO{c.co_number}<br />Achieved</th>
                      <th className="fixed-head" rowSpan={2}>CO{c.co_number}<br />Weightage</th>
                    </React.Fragment>
                  ))}
                  <th className="pct-head" colSpan={coSummary.cos.length}>% CO ACHIEVED</th>
                </tr>
                <tr>
                  {coSummary.cos.map((c) => (
                    <th className="pct-head" key={`p-${c.label}`}>CO {c.co_number}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {coSummary.students.map((s) => (
                  <tr key={s.student_id}>
                    <td>{s.sr_no}</td>
                    <td>{s.roll_no}</td>
                    <td>{s.sap_no}</td>
                    <td className="left">{s.full_name}</td>
                    {coSummary.cos.map((c) => {
                      const item = s.co_breakdown[c.label];
                      return (
                        <React.Fragment key={`${s.student_id}-${c.label}`}>
                          <td>{item.achieved.toFixed(2)}</td>
                          <td>{item.weightage.toFixed(2)}</td>
                        </React.Fragment>
                      );
                    })}
                    {coSummary.cos.map((c) => (
                      <td className="pct-cell" key={`${s.student_id}-p-${c.label}`}>
                        {s.co_breakdown[c.label].percent.toFixed(2)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
