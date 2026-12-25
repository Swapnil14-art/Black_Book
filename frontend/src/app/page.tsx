"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, downloadExport, getAnswerSheetUrl } from "@/lib/api";

type AppScreen = "home" | "setup" | "studio";
type CenterMode = "empty" | "verify" | "grid" | "co";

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

interface CourseOutcome {
  co_number: number;
  co_code: string;
  description: string;
  blooms_level?: string | null;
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
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [jobMessage, setJobMessage] = useState("");

  const [screen, setScreen] = useState<AppScreen>("home");
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState("");
  const [courseOutcomes, setCourseOutcomes] = useState<CourseOutcome[]>([]);
  const [exams, setExams] = useState<ExamListItem[]>([]);

  // Modal: New Subject
  const [showNewSubjectModal, setShowNewSubjectModal] = useState(false);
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

  // Left Pane: Sources upload state
  const [studentFile, setStudentFile] = useState<File | null>(null);
  const [policyFile, setPolicyFile] = useState<File | null>(null);
  const [examFile, setExamFile] = useState<File | null>(null);
  const [assessmentHint, setAssessmentHint] = useState("");
  const [showReplaceSetup, setShowReplaceSetup] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  // Center Pane state
  const [centerMode, setCenterMode] = useState<CenterMode>("empty");
  const [activeExamId, setActiveExamId] = useState("");

  // Verification state
  const [verifyFilename, setVerifyFilename] = useState("");
  const [verifyAssessment, setVerifyAssessment] = useState("");
  const [verifyTotalMarks, setVerifyTotalMarks] = useState("");
  const [verifyQuestions, setVerifyQuestions] = useState<VerifyQuestion[]>([]);
  const [verifyCos, setVerifyCos] = useState<{ co_number: number; co_code: string }[]>([]);
  const [verifyRawText, setVerifyRawText] = useState("");
  const [verifyWarning, setVerifyWarning] = useState("");
  const [reanalyzing, setReanalyzing] = useState(false);

  // Marks grid state
  const [grid, setGrid] = useState<GridPayload | null>(null);
  const [marksDraft, setMarksDraft] = useState<Record<string, Record<string, string>>>({});
  const [saveState, setSaveState] = useState("Ready");
  const dirtyRef = useRef<
    Map<string, { student_id: string; question_id: string; marks_obtained: number | null }>
  >(new Map());
  const flushTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // CO Summary state
  const [coSummary, setCoSummary] = useState<CoSummaryPayload | null>(null);
  const [exporting, setExporting] = useState("");

  // Right Pane: Answer Sheets for active exam
  const [answerSheets, setAnswerSheets] = useState<AnswerSheetItem[]>([]);
  const [uploadingSheet, setUploadingSheet] = useState(false);

  const selectedSubject = subjects.find((s) => s.id === selectedSubjectId) ?? null;
  const activeExam = exams.find((e) => e.id === activeExamId) ?? null;
  const setupComplete = Boolean(
    selectedSubject && selectedSubject.student_count > 0 && selectedSubject.co_count > 0
  );

  const loadSubjects = useCallback(async () => {
    const list = await apiFetch<Subject[]>("/api/subjects");
    setSubjects(list);
    return list;
  }, []);

  const loadSubjectDetails = useCallback(async (subjectId: string) => {
    if (!subjectId) {
      setCourseOutcomes([]);
      setExams([]);
      return;
    }
    const [detail, examList] = await Promise.all([
      apiFetch<{ course_outcomes: CourseOutcome[] }>(`/api/subjects/${subjectId}`),
      apiFetch<ExamListItem[]>(`/api/subjects/${subjectId}/exams`),
    ]);
    setCourseOutcomes(detail.course_outcomes ?? []);
    setExams(examList);
  }, []);

  const loadAnswerSheets = useCallback(async (examId: string) => {
    if (!examId) {
      setAnswerSheets([]);
      return;
    }
    try {
      const data = await apiFetch<{ items: AnswerSheetItem[] }>(
        `/api/exams/${examId}/answer-sheets`
      );
      setAnswerSheets(data.items);
    } catch {
      setAnswerSheets([]);
    }
  }, []);

  useEffect(() => {
    loadSubjects().catch((e) => setError(e instanceof Error ? e.message : "Backend offline"));
  }, [loadSubjects]);

  useEffect(() => {
    if (selectedSubjectId) {
      loadSubjectDetails(selectedSubjectId).catch((e) => setError(e.message));
    }
  }, [selectedSubjectId, loadSubjectDetails]);

  useEffect(() => {
    if (activeExamId) {
      void loadAnswerSheets(activeExamId);
    } else {
      setAnswerSheets([]);
    }
  }, [activeExamId, loadAnswerSheets]);

  const enterSubject = (subj: Subject) => {
    setError("");
    setNotice("");
    setJobMessage("");
    setSelectedSubjectId(subj.id);
    setActiveExamId("");
    setGrid(null);
    setCoSummary(null);
    setAnswerSheets([]);
    setStudentFile(null);
    setPolicyFile(null);
    setExamFile(null);
    setCenterMode("empty");
    if (subj.student_count > 0 && subj.co_count > 0) {
      setScreen("studio");
    } else {
      setScreen("setup");
    }
  };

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
      setActiveExamId("");
      setCenterMode("empty");
      setShowNewSubjectModal(false);
      setShowReplaceSetup(false);
      setScreen("setup");
      setNotice(`Created "${created.subject_name}". Upload Student List and Course Policy to finish setup.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create subject");
    }
  };

  const pollJob = async (jobId: string) => {
    setJobMessage(`Queued job ${jobId.slice(0, 8)}...`);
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
          `Processed via ${status.extraction_method ?? "parser"} (OCR pages: ${status.pages_ocr_fallback ?? 0})`
        );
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
    await pollJob(accepted.job_id);
    return { exam_id: accepted.exam_id };
  };

  const handleSubmitPipeline = async () => {
    if (!selectedSubjectId) return;
    if (!studentFile && !policyFile && !examFile) {
      setError("Select at least one file before submitting.");
      return;
    }
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      if (studentFile) {
        setJobMessage("Step 1: Importing Student List...");
        await uploadOne("students", studentFile);
        setStudentFile(null);
      }
      if (policyFile) {
        setJobMessage("Step 2: Extracting Course Policy & COs...");
        await uploadOne("policy", policyFile);
        setPolicyFile(null);
      }
      let createdExamId: string | undefined;
      if (examFile) {
        setJobMessage("Step 3: Extracting Question Paper & Linking COs...");
        const res = await uploadOne("exam", examFile);
        createdExamId = res.exam_id;
        setExamFile(null);
        setAssessmentHint("");
      }
      const updatedSubjects = await loadSubjects();
      await loadSubjectDetails(selectedSubjectId);
      setJobMessage("");
      setShowReplaceSetup(false);

      if (createdExamId) {
        setScreen("studio");
        setNotice("Question paper processed. Verify the Question–CO mapping below.");
        await openVerification(createdExamId);
      } else {
        const refreshed = updatedSubjects.find((s) => s.id === selectedSubjectId);
        if (refreshed && refreshed.student_count > 0 && refreshed.co_count > 0) {
          setScreen("studio");
          setNotice("Course setup complete and locked! You can now upload Question Papers.");
        } else {
          setNotice("Saved! Upload the remaining setup file to unlock the Studio.");
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Pipeline failed");
    } finally {
      setSubmitting(false);
    }
  };

  const openVerification = async (examId: string) => {
    setError("");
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
      setCenterMode("verify");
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
      }>(`/api/exams/${activeExamId}/reanalyze-co`, { method: "POST" });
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
          questions: verifyQuestions.map((q, i) => ({ ...q, display_order: i + 1 })),
        }),
      });
      await loadSubjectDetails(selectedSubjectId);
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
      setCenterMode("grid");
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
        prev ? { ...prev, exam: { ...prev.exam, progress: res.progress } } : prev
      );
      setExams((prev) =>
        prev.map((ex) =>
          ex.id === activeExamId
            ? {
                ...ex,
                students_entered: res.progress.students_entered,
                students_total: res.progress.students_total,
              }
            : ex
        )
      );
    } catch (err) {
      setSaveState("Save failed");
      setError(err instanceof Error ? err.message : "Auto-save failed");
    }
  }, [activeExamId]);

  const handleCellChange = (
    studentId: string,
    questionId: string,
    maxMarks: number,
    raw: string
  ) => {
    setMarksDraft((prev) => ({
      ...prev,
      [studentId]: { ...(prev[studentId] ?? {}), [questionId]: raw },
    }));

    const trimmed = raw.trim();
    if (trimmed !== "") {
      const num = Number(trimmed);
      if (Number.isNaN(num) || num < 0 || num > maxMarks) {
        setSaveState("Invalid value");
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

    setSaveState("Unsaved...");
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
      setCenterMode("co");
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

  const handleUploadAnswerSheet = async (file: File | undefined) => {
    if (!file || !activeExamId) return;
    setError("");
    setNotice("");
    setUploadingSheet(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      await apiFetch<AnswerSheetItem>(`/api/exams/${activeExamId}/answer-sheets`, {
        method: "POST",
        body: fd,
      });
      await loadAnswerSheets(activeExamId);
      await loadSubjectDetails(selectedSubjectId);
      setNotice(`Uploaded answer sheet: ${file.name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload answer sheet");
    } finally {
      setUploadingSheet(false);
    }
  };

  const handleDeleteAnswerSheet = async (sheetId: string, filename: string) => {
    if (!activeExamId) return;
    if (!window.confirm(`Delete answer sheet "${filename}"?`)) return;
    setError("");
    try {
      await apiFetch(`/api/exams/${activeExamId}/answer-sheets/${sheetId}`, {
        method: "DELETE",
      });
      setAnswerSheets((prev) => prev.filter((s) => s.id !== sheetId));
      await loadSubjectDetails(selectedSubjectId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete answer sheet");
    }
  };

  const handleDeleteExam = async (examId: string, name: string) => {
    if (!window.confirm(`Delete "${name}" and all its marks?`)) return;
    setError("");
    setNotice("");
    try {
      await apiFetch(`/api/exams/${examId}`, { method: "DELETE" });
      if (activeExamId === examId) {
        setActiveExamId("");
        setGrid(null);
        setCoSummary(null);
        setAnswerSheets([]);
        setCenterMode("empty");
      }
      await loadSubjectDetails(selectedSubjectId);
      setNotice(`Deleted exam: ${name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete exam");
    }
  };

  const selectExamCard = (ex: ExamListItem) => {
    setActiveExamId(ex.id);
    if (ex.status === "pending_verification") {
      void openVerification(ex.id);
    } else if (ex.status === "draft" || ex.status === "completed") {
      void openGrid(ex.id);
    }
  };

  const verifySum = verifyQuestions.reduce((s, q) => s + Number(q.max_marks || 0), 0);
  const canOpenGrid = Boolean(
    activeExam && (activeExam.status === "draft" || activeExam.status === "completed")
  );

  return (
    <div className="nb-shell">
      {/* Top Bar */}
      <header className="nb-topbar">
        <div className="nb-brand" style={{ cursor: "pointer" }} onClick={() => setScreen("home")}>
          <div className="nb-logo">CO</div>
          <div>
            <div className="nb-brand-title">CO-PO Studio</div>
            <div className="nb-brand-sub">SVKM&apos;s NMIMS Faculty Workspace</div>
          </div>
        </div>

        <div className="nb-top-center">
          {screen !== "home" && selectedSubject && (
            <>
              <button
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setScreen("home");
                  setError("");
                  setNotice("");
                }}
              >
                ← All Subjects
              </button>
              <span className="badge badge-info" style={{ fontSize: 12, padding: "5px 12px" }}>
                {selectedSubject.subject_name} · {selectedSubject.semester}
              </span>
            </>
          )}
        </div>

        <div className="nb-top-actions">
          {screen === "studio" && centerMode === "grid" && (
            <span
              className={`badge ${
                saveState.includes("fail") || saveState.includes("Invalid")
                  ? "badge-err"
                  : saveState.includes("Saving") || saveState.includes("Unsaved")
                    ? "badge-warn"
                    : "badge-ok"
              }`}
            >
              ● {saveState}
            </span>
          )}
          <button className="btn" onClick={() => setShowNewSubjectModal(true)}>
            + New Subject
          </button>
        </div>
      </header>

      {/* Alerts */}
      {error && (
        <div className="nb-alert nb-alert-err">
          <span>{error}</span>
          <button className="btn btn-secondary btn-sm" onClick={() => setError("")}>
            Dismiss
          </button>
        </div>
      )}
      {notice && (
        <div className="nb-alert nb-alert-ok">
          <span>{notice}</span>
          <button className="btn btn-secondary btn-sm" onClick={() => setNotice("")}>
            Dismiss
          </button>
        </div>
      )}
      {jobMessage && (
        <div className="nb-alert nb-alert-info">
          <span>{jobMessage}</span>
        </div>
      )}

      {/* SCREEN 1: HOME GALLERY (Subject Cards) */}
      {screen === "home" && (
        <div className="nb-page-scroll">
          <div className="nb-home-inner">
            <div className="nb-home-hero">
              <div>
                <h2>Your Subjects</h2>
                <p>Select a subject to manage exams, marks, and CO attainment — or create a new one.</p>
              </div>
              <span className="badge">{subjects.length} subjects</span>
            </div>

            <div className="nb-gallery-grid">
              <button
                type="button"
                className="nb-subject-card nb-subject-card-new"
                onClick={() => setShowNewSubjectModal(true)}
              >
                <div className="nb-plus-circle">+</div>
                <div style={{ fontWeight: 600, fontSize: 15 }}>Create new subject</div>
                <div className="note">Set up course roster &amp; policy once</div>
              </button>

              {subjects.map((subj) => {
                const ready = subj.student_count > 0 && subj.co_count > 0;
                return (
                  <button
                    key={subj.id}
                    type="button"
                    className="nb-subject-card"
                    onClick={() => enterSubject(subj)}
                  >
                    <div>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                        <span className="badge">{subj.semester} · {subj.academic_year}</span>
                        <span className={`badge ${ready ? "badge-ok" : "badge-warn"}`}>
                          {ready ? "Ready" : "Setup"}
                        </span>
                      </div>
                      <div className="nb-card-title">{subj.subject_name}</div>
                      <div className="nb-card-sub">
                        {subj.programme} · {subj.branch}
                      </div>
                      <div className="nb-card-sub" style={{ marginTop: 2 }}>
                        {subj.faculty_name}
                      </div>
                    </div>
                    <div className="nb-card-foot">
                      <span>{subj.student_count} students · {subj.co_count} COs</span>
                      <span style={{ color: "var(--accent)", fontWeight: 600 }}>
                        {ready ? "Open Studio →" : "Setup →"}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* SCREEN 2: FIRST-TIME COURSE SETUP (Student List + Course Policy) */}
      {screen === "setup" && selectedSubject && (
        <div className="nb-page-scroll">
          <div className="nb-setup-wrap">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, marginBottom: 18 }}>
              <div>
                <span className="badge badge-info" style={{ marginBottom: 8 }}>Step 1 · One-Time Course Setup</span>
                <h2 style={{ margin: "0 0 4px", fontSize: 22, fontWeight: 600 }}>
                  {selectedSubject.subject_name}
                </h2>
                <div className="note" style={{ fontSize: 13 }}>
                  {selectedSubject.programme} · {selectedSubject.branch} · {selectedSubject.semester} · {selectedSubject.academic_year}
                </div>
              </div>
              {setupComplete && (
                <button className="btn btn-secondary" onClick={() => setScreen("studio")}>
                  Skip to Studio →
                </button>
              )}
            </div>

            <div className="nb-setup-step">
              <div style={{ display: "flex", gap: 12, flex: 1, minWidth: 0 }}>
                <div className="nb-setup-num">1</div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 3 }}>
                    Student List (.xlsx / .csv)
                  </div>
                  <div className="note" style={{ marginBottom: 8 }}>
                    Parsed deterministically using pandas / openpyxl — upload once per subject.
                  </div>
                  <input
                    type="file"
                    accept=".xlsx,.xls,.csv"
                    disabled={submitting}
                    onChange={(e) => setStudentFile(e.target.files?.[0] ?? null)}
                  />
                  {studentFile && <div className="note" style={{ marginTop: 4 }}>Selected: {studentFile.name}</div>}
                </div>
              </div>
              <span className={`badge ${selectedSubject.student_count > 0 ? "badge-ok" : "badge-warn"}`}>
                {selectedSubject.student_count > 0 ? `✓ ${selectedSubject.student_count} saved` : "Required"}
              </span>
            </div>

            <div className="nb-setup-step">
              <div style={{ display: "flex", gap: 12, flex: 1, minWidth: 0 }}>
                <div className="nb-setup-num">2</div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 3 }}>
                    Course Policy (.pdf / .docx)
                  </div>
                  <div className="note" style={{ marginBottom: 8 }}>
                    Extracts banner metadata &amp; Course Outcomes (CO1–CO6) — reused for every exam.
                  </div>
                  <input
                    type="file"
                    accept=".pdf,.docx"
                    disabled={submitting}
                    onChange={(e) => setPolicyFile(e.target.files?.[0] ?? null)}
                  />
                  {policyFile && <div className="note" style={{ marginTop: 4 }}>Selected: {policyFile.name}</div>}
                </div>
              </div>
              <span className={`badge ${selectedSubject.co_count > 0 ? "badge-ok" : "badge-warn"}`}>
                {selectedSubject.co_count > 0 ? `✓ ${selectedSubject.co_count} COs saved` : "Required"}
              </span>
            </div>

            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 20, gap: 10 }}>
              <button className="btn btn-secondary" onClick={() => setScreen("home")}>
                ← Back to Subjects
              </button>
              <button
                className="btn"
                disabled={submitting || (!studentFile && !policyFile && !setupComplete)}
                onClick={() => {
                  if (!studentFile && !policyFile && setupComplete) {
                    setScreen("studio");
                  } else {
                    void handleSubmitPipeline();
                  }
                }}
              >
                {submitting
                  ? "Processing Setup..."
                  : !studentFile && !policyFile && setupComplete
                    ? "Open Studio →"
                    : "Save & Open Studio →"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* SCREEN 3: 3-Pane NotebookLM-Style Subject Studio */}
      {screen === "studio" && (
      <div className="nb-workspace">
        {/* LEFT PANE: SOURCES */}
        <aside className="nb-pane">
          <div className="nb-pane-header">
            <span className="nb-pane-title">Sources</span>
            {selectedSubject && (
              <span className={`badge ${setupComplete ? "badge-ok" : "badge-warn"}`}>
                {setupComplete ? "Locked" : "Setup"}
              </span>
            )}
          </div>
          <div className="nb-pane-body">
            {!selectedSubject ? (
              <div className="note">
                Click <strong>+ New Subject</strong> in the top bar to add your first course.
              </div>
            ) : (
              <>
                {/* Saved Sources Summary */}
                <div className="nb-section">
                  <div className="nb-section-head">
                    <span className="nb-section-title">Course Setup</span>
                    {setupComplete && (
                      <button
                        className="btn btn-secondary btn-sm"
                        onClick={() => {
                          setStudentFile(null);
                          setPolicyFile(null);
                          setScreen("setup");
                        }}
                      >
                        Unlock / Replace
                      </button>
                    )}
                  </div>

                  <div className="nb-source-item">
                    <div>
                      <div className="nb-source-name">Student Roster</div>
                      <div className="nb-source-meta">
                        {selectedSubject.student_count} students saved
                      </div>
                    </div>
                    <span className={`badge ${selectedSubject.student_count > 0 ? "badge-ok" : "badge-warn"}`}>
                      {selectedSubject.student_count > 0 ? "✓" : "Needed"}
                    </span>
                  </div>

                  <div className="nb-source-item">
                    <div>
                      <div className="nb-source-name">Course Policy</div>
                      <div className="nb-source-meta">
                        {selectedSubject.co_count} COs extracted
                      </div>
                    </div>
                    <span className={`badge ${selectedSubject.co_count > 0 ? "badge-ok" : "badge-warn"}`}>
                      {selectedSubject.co_count > 0 ? "✓" : "Needed"}
                    </span>
                  </div>

                  {(!setupComplete || showReplaceSetup) && (
                    <div style={{ display: "grid", gap: 8, marginTop: 10 }}>
                      <div>
                        <div className="nb-source-meta" style={{ marginBottom: 3, fontWeight: 600 }}>
                          Student List (.xlsx / .csv)
                        </div>
                        <input
                          type="file"
                          accept=".xlsx,.xls,.csv"
                          disabled={submitting}
                          onChange={(e) => setStudentFile(e.target.files?.[0] ?? null)}
                        />
                      </div>
                      <div>
                        <div className="nb-source-meta" style={{ marginBottom: 3, fontWeight: 600 }}>
                          Course Policy (.pdf / .docx)
                        </div>
                        <input
                          type="file"
                          accept=".pdf,.docx"
                          disabled={submitting}
                          onChange={(e) => setPolicyFile(e.target.files?.[0] ?? null)}
                        />
                      </div>
                      <button
                        className="btn btn-sm"
                        disabled={submitting || (!studentFile && !policyFile)}
                        onClick={() => void handleSubmitPipeline()}
                      >
                        {submitting ? "Processing..." : "Save Setup Sources"}
                      </button>
                    </div>
                  )}
                </div>

                {/* Add Question Paper */}
                {setupComplete && (
                  <div className="nb-section">
                    <div className="nb-section-head">
                      <span className="nb-section-title">Add Question Paper</span>
                    </div>
                    <div style={{ display: "grid", gap: 8 }}>
                      <input
                        className="nb-input"
                        placeholder="Assessment name (optional)"
                        value={assessmentHint}
                        disabled={submitting}
                        onChange={(e) => setAssessmentHint(e.target.value)}
                      />
                      <input
                        type="file"
                        accept=".pdf,.docx"
                        disabled={submitting}
                        onChange={(e) => setExamFile(e.target.files?.[0] ?? null)}
                      />
                      {examFile && (
                        <div className="nb-source-meta">Selected: {examFile.name}</div>
                      )}
                      <button
                        className="btn"
                        disabled={submitting || !examFile}
                        onClick={() => void handleSubmitPipeline()}
                      >
                        {submitting ? "Extracting..." : "Create CO Mapping →"}
                      </button>
                    </div>
                  </div>
                )}

                {/* Extracted COs Reference List */}
                <div className="nb-section">
                  <div className="nb-section-head">
                    <span className="nb-section-title">Course Outcomes</span>
                    <span className="badge">{courseOutcomes.length}</span>
                  </div>
                  {courseOutcomes.length === 0 ? (
                    <div className="note">Upload Course Policy to extract COs.</div>
                  ) : (
                    courseOutcomes.map((co) => (
                      <div key={co.co_number} className="nb-co-item">
                        <span className="nb-co-tag">{co.co_code}</span>
                        <span>{co.description}</span>
                      </div>
                    ))
                  )}
                </div>
              </>
            )}
          </div>
        </aside>

        {/* CENTER PANE: MAIN WORKSPACE */}
        <main className="nb-pane">
          <div className="nb-pane-header">
            <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
              <span className="nb-pane-title" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {activeExam ? activeExam.assessment_name : "Workspace"}
              </span>
              {activeExam && (
                <span className={`badge ${activeExam.status === "completed" ? "badge-ok" : activeExam.status === "draft" ? "badge-info" : activeExam.status === "failed" ? "badge-err" : "badge-warn"}`}>
                  {activeExam.status.replace("_", " ")}
                </span>
              )}
            </div>

            {activeExam && (
              <div className="nb-mode-tabs">
                <button
                  className={`nb-mode-tab ${centerMode === "verify" ? "active" : ""}`}
                  onClick={() => void openVerification(activeExam.id)}
                >
                  Verify COs
                </button>
                <button
                  className={`nb-mode-tab ${centerMode === "grid" ? "active" : ""}`}
                  disabled={!canOpenGrid}
                  onClick={() => void openGrid(activeExam.id)}
                >
                  Marks Grid
                </button>
                <button
                  className={`nb-mode-tab ${centerMode === "co" ? "active" : ""}`}
                  disabled={!canOpenGrid}
                  onClick={() => void openCoSummary(activeExam.id)}
                >
                  CO Attainment
                </button>
              </div>
            )}
          </div>

          <div className="nb-pane-body">
            {centerMode === "empty" && (
              <div className="nb-empty">
                <div className="nb-empty-icon">✦</div>
                <h3>
                  {!selectedSubject
                    ? "Welcome to CO-PO Studio"
                    : !setupComplete
                      ? "Complete Course Setup"
                      : "Ready for Exam Processing"}
                </h3>
                <p>
                  {!selectedSubject
                    ? "Create a subject, upload your student list & course policy once, then process any exam paper with live CO mapping and exports."
                    : !setupComplete
                      ? "Upload your Student List (.xlsx/.csv) and Course Policy (.pdf/.docx) in the Sources panel on the left."
                      : "Select an exam from the Studio panel on the right, or upload a new Question Paper on the left to extract Question–CO mappings."}
                </p>
              </div>
            )}

            {centerMode === "verify" && (
              <>
                {(verifyWarning || verifyQuestions.length === 0) && (
                  <div
                    className={`nb-alert ${
                      verifyWarning.toLowerCase().includes("course policy")
                        ? "nb-alert-err"
                        : "nb-alert-warn"
                    }`}
                    style={{ margin: 0 }}
                  >
                    <span>
                      {verifyWarning ||
                        "0 question parts detected. Inspect the extracted text below or upload the correct Question Paper."}
                    </span>
                  </div>
                )}

                <div className="row-actions">
                  <input
                    className="nb-input"
                    style={{ width: 230 }}
                    placeholder="Assessment (Not detected)"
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
                      verifyQuestions.length > 0 &&
                      Number(verifyTotalMarks) > 0 &&
                      verifySum === Number(verifyTotalMarks)
                        ? "badge-ok"
                        : "badge-warn"
                    }`}
                  >
                    Sum: {verifySum} / {verifyTotalMarks || "—"}
                  </span>
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() =>
                      setVerifyQuestions((prev) => [
                        ...prev,
                        {
                          question_label: `Q${prev.length + 1}`,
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
                    className="btn btn-secondary btn-sm"
                    disabled={reanalyzing}
                    onClick={() => void reanalyzeCoMapping()}
                  >
                    {reanalyzing ? "Re-analyzing..." : "↻ Re-analyze COs"}
                  </button>
                  <button
                    className="btn btn-sm"
                    disabled={reanalyzing}
                    onClick={() => void confirmVerification()}
                  >
                    Confirm &amp; Unlock Marks →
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
                        <th className="fixed-head">Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {verifyQuestions.map((q, idx) => (
                        <tr key={idx}>
                          <td>
                            <input
                              className="verify-input"
                              value={q.question_label}
                              onChange={(e) =>
                                setVerifyQuestions((p) =>
                                  p.map((item, i) =>
                                    i === idx ? { ...item, question_label: e.target.value } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td>
                            <input
                              className="verify-input"
                              value={q.part_label}
                              onChange={(e) =>
                                setVerifyQuestions((p) =>
                                  p.map((item, i) =>
                                    i === idx ? { ...item, part_label: e.target.value } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td>
                            <select
                              className="verify-input"
                              value={q.co_number}
                              onChange={(e) =>
                                setVerifyQuestions((p) =>
                                  p.map((item, i) =>
                                    i === idx ? { ...item, co_number: Number(e.target.value) } : item
                                  )
                                )
                              }
                            >
                              {(verifyCos.length
                                ? verifyCos
                                : [{ co_number: 1, co_code: "CO1" }]
                              ).map((c) => (
                                <option key={c.co_number} value={c.co_number}>
                                  {c.co_code}
                                </option>
                              ))}
                            </select>
                          </td>
                          <td>
                            <input
                              type="number"
                              step="0.5"
                              min="0.5"
                              className="verify-input"
                              value={q.max_marks}
                              onChange={(e) =>
                                setVerifyQuestions((p) =>
                                  p.map((item, i) =>
                                    i === idx ? { ...item, max_marks: Number(e.target.value) } : item
                                  )
                                )
                              }
                            />
                          </td>
                          <td>{q.co_source ?? "manual"}</td>
                          <td>
                            <button
                              className="btn btn-danger btn-sm"
                              onClick={() =>
                                setVerifyQuestions((p) => p.filter((_, i) => i !== idx))
                              }
                            >
                              Remove
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {verifyRawText && (
                  <details open={verifyQuestions.length === 0}>
                    <summary>
                      Inspect Extracted Question Paper Text
                      {verifyFilename ? `: ${verifyFilename}` : ""}
                    </summary>
                    <pre
                      style={{
                        whiteSpace: "pre-wrap",
                        fontSize: 11,
                        marginTop: 8,
                        maxHeight: 240,
                        overflow: "auto",
                      }}
                    >
                      {verifyRawText}
                    </pre>
                  </details>
                )}
              </>
            )}

            {centerMode === "grid" && grid && (
              <>
                <div className="row-actions" style={{ justifyContent: "space-between" }}>
                  <span className="badge badge-info">
                    Progress: {grid.exam.progress.students_entered}/{grid.exam.progress.students_total} students
                  </span>
                  <span className="note">
                    Use <strong>Enter</strong> (down) / <strong>Tab</strong> (right) · auto-saves continuously
                  </span>
                </div>

                <div>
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
                                const invalid =
                                  val.trim() !== "" &&
                                  (Number.isNaN(num) || num < 0 || num > q.max_marks);
                                return (
                                  <td key={q.id} style={{ padding: 0 }}>
                                    <input
                                      id={`cell-${rIdx}-${cIdx}`}
                                      className={`cell-input ${invalid ? "invalid" : ""}`}
                                      value={val}
                                      onChange={(e) =>
                                        handleCellChange(s.id, q.id, q.max_marks, e.target.value)
                                      }
                                      onKeyDown={(e) => {
                                        if (e.key === "Enter") {
                                          e.preventDefault();
                                          document
                                            .getElementById(
                                              `cell-${e.shiftKey ? rIdx - 1 : rIdx + 1}-${cIdx}`
                                            )
                                            ?.focus();
                                        }
                                      }}
                                    />
                                  </td>
                                );
                              })}
                              <td
                                style={{
                                  fontWeight: 700,
                                  background: exceedsMax
                                    ? "#fee2e2"
                                    : hasAny
                                      ? "#f3f4f6"
                                      : "#ffffff",
                                  color: exceedsMax ? "#991b1b" : "#111827",
                                }}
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
              </>
            )}

            {centerMode === "co" && coSummary && (
              <div>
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
                            <th className="fixed-head" rowSpan={2}>
                              CO{c.co_number}<br />Achieved
                            </th>
                            <th className="fixed-head" rowSpan={2}>
                              CO{c.co_number}<br />Weightage
                            </th>
                          </React.Fragment>
                        ))}
                        <th className="pct-head" colSpan={coSummary.cos.length}>
                          % CO ACHIEVED
                        </th>
                      </tr>
                      <tr>
                        {coSummary.cos.map((c) => (
                          <th className="pct-head" key={`p-${c.label}`}>
                            CO {c.co_number}
                          </th>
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
        </main>

        {/* RIGHT PANE: STUDIO (EXAMS, EXPORTS, ANSWER SHEETS) */}
        <aside className="nb-pane">
          <div className="nb-pane-header">
            <span className="nb-pane-title">Studio</span>
            <span className="badge">{exams.length} exams</span>
          </div>
          <div className="nb-pane-body">
            {/* Export Studio */}
            <div className="nb-section">
              <div className="nb-section-head">
                <span className="nb-section-title">Exports</span>
              </div>
              <div className="nb-studio-grid">
                <button
                  className="nb-studio-tile"
                  disabled={!canOpenGrid || !!exporting}
                  onClick={() => void handleExport("xlsx", "co_attainment")}
                >
                  <strong>CO Excel</strong>
                  <span>{exporting === "xlsx-co_attainment" ? "Building..." : ".xlsx (live formulas)"}</span>
                </button>
                <button
                  className="nb-studio-tile"
                  disabled={!canOpenGrid || !!exporting}
                  onClick={() => void handleExport("pdf", "co_attainment")}
                >
                  <strong>CO PDF</strong>
                  <span>{exporting === "pdf-co_attainment" ? "Building..." : "Landscape .pdf"}</span>
                </button>
                <button
                  className="nb-studio-tile"
                  style={{ gridColumn: "1 / -1" }}
                  disabled={!canOpenGrid || !!exporting}
                  onClick={() => void handleExport("xlsx", "raw_marks")}
                >
                  <strong>Raw Marks Sheet</strong>
                  <span>{exporting === "xlsx-raw_marks" ? "Building..." : "Download NMIMS .xlsx template"}</span>
                </button>
              </div>
            </div>

            {/* Answer Sheets (max 5 for selected exam) */}
            <div className="nb-section">
              <div className="nb-section-head">
                <span className="nb-section-title">Answer Sheets</span>
                <span className={`badge ${answerSheets.length >= 5 ? "badge-warn" : ""}`}>
                  {activeExam ? `${answerSheets.length}/5` : "—"}
                </span>
              </div>
              {!activeExam ? (
                <div className="note">Select an exam below to manage sample copies (max 5).</div>
              ) : (
                <>
                  <div style={{ marginBottom: 8 }}>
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
                    <div className="note" style={{ marginTop: 4 }}>
                      {answerSheets.length >= 5
                        ? "Limit reached (5/5). Delete one to add."
                        : uploadingSheet
                          ? "Uploading..."
                          : "PDF / Word · max 5 per exam"}
                    </div>
                  </div>
                  {answerSheets.map((sh) => (
                    <div key={sh.id} className="nb-sheet-row">
                      <div className="nb-sheet-name" title={sh.original_filename}>
                        {sh.original_filename}
                      </div>
                      <div style={{ display: "flex", gap: 5, alignItems: "center" }}>
                        <a
                          className="btn btn-secondary btn-sm"
                          href={getAnswerSheetUrl(activeExam.id, sh.id, false)}
                          target="_blank"
                          rel="noreferrer"
                        >
                          View
                        </a>
                        <a
                          className="btn btn-sm"
                          href={getAnswerSheetUrl(activeExam.id, sh.id, true)}
                        >
                          Download
                        </a>
                        <button
                          className="btn btn-danger btn-sm"
                          onClick={() => void handleDeleteAnswerSheet(sh.id, sh.original_filename)}
                        >
                          ×
                        </button>
                      </div>
                    </div>
                  ))}
                </>
              )}
            </div>

            {/* Exams & Drafts List */}
            <div className="nb-section">
              <div className="nb-section-head">
                <span className="nb-section-title">Exams &amp; Drafts</span>
              </div>
              {exams.length === 0 ? (
                <div className="note">No exams yet. Upload a Question Paper from Sources.</div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {exams.map((ex) => (
                    <div
                      key={ex.id}
                      className={`nb-exam-card ${activeExamId === ex.id ? "active" : ""}`}
                      onClick={() => selectExamCard(ex)}
                    >
                      <div className="nb-exam-title">{ex.assessment_name}</div>
                      <div className="nb-exam-meta">
                        <span>{ex.students_entered}/{ex.students_total} entered</span>
                        <span>{ex.answer_sheet_count ?? 0}/5 sheets</span>
                      </div>
                      <div
                        className="nb-exam-actions"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {ex.status === "pending_verification" && (
                          <button
                            className="btn btn-sm"
                            onClick={() => void openVerification(ex.id)}
                          >
                            Verify
                          </button>
                        )}
                        {(ex.status === "draft" || ex.status === "completed") && (
                          <>
                            <button
                              className="btn btn-sm"
                              onClick={() => void openGrid(ex.id)}
                            >
                              Marks
                            </button>
                            <button
                              className="btn btn-secondary btn-sm"
                              onClick={() => void openCoSummary(ex.id)}
                            >
                              CO %
                            </button>
                          </>
                        )}
                        {ex.status === "failed" && (
                          <span className="badge badge-err">Failed</span>
                        )}
                        <button
                          className="btn btn-danger btn-sm"
                          onClick={() => void handleDeleteExam(ex.id, ex.assessment_name)}
                        >
                          Delete
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </aside>
      </div>
      )}

      {/* Create Subject Modal */}
      {showNewSubjectModal && (
        <div
          className="nb-modal-backdrop"
          onClick={() => setShowNewSubjectModal(false)}
        >
          <div className="nb-modal" onClick={(e) => e.stopPropagation()}>
            <h2>Create New Subject</h2>
            <form onSubmit={handleCreateSubject} style={{ display: "grid", gap: 10 }}>
              <div className="nb-form-grid">
                <input
                  className="nb-input"
                  placeholder="Institute Name"
                  value={newSubject.institute_name}
                  onChange={(e) => setNewSubject({ ...newSubject, institute_name: e.target.value })}
                  required
                />
                <input
                  className="nb-input"
                  placeholder="School Name"
                  value={newSubject.school_name}
                  onChange={(e) => setNewSubject({ ...newSubject, school_name: e.target.value })}
                />
                <input
                  className="nb-input"
                  placeholder="Programme (e.g. B.Tech.)"
                  value={newSubject.programme}
                  onChange={(e) => setNewSubject({ ...newSubject, programme: e.target.value })}
                  required
                />
                <input
                  className="nb-input"
                  placeholder="Branch"
                  value={newSubject.branch}
                  onChange={(e) => setNewSubject({ ...newSubject, branch: e.target.value })}
                  required
                />
                <input
                  className="nb-input"
                  placeholder="Year (e.g. Third Year)"
                  value={newSubject.year_of_study}
                  onChange={(e) => setNewSubject({ ...newSubject, year_of_study: e.target.value })}
                  required
                />
                <input
                  className="nb-input"
                  placeholder="Semester (e.g. Sem V)"
                  value={newSubject.semester}
                  onChange={(e) => setNewSubject({ ...newSubject, semester: e.target.value })}
                  required
                />
                <input
                  className="nb-input"
                  placeholder="Academic Year (2026-27)"
                  value={newSubject.academic_year}
                  onChange={(e) => setNewSubject({ ...newSubject, academic_year: e.target.value })}
                  required
                />
                <input
                  className="nb-input"
                  placeholder="Subject Name"
                  value={newSubject.subject_name}
                  onChange={(e) => setNewSubject({ ...newSubject, subject_name: e.target.value })}
                  required
                />
              </div>
              <input
                className="nb-input"
                placeholder="Faculty Name"
                value={newSubject.faculty_name}
                onChange={(e) => setNewSubject({ ...newSubject, faculty_name: e.target.value })}
                required
              />
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 6 }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setShowNewSubjectModal(false)}
                >
                  Cancel
                </button>
                <button className="btn" type="submit">
                  + Create Subject
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
