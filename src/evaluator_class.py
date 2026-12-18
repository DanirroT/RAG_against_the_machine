from __future__ import annotations
from pathlib import Path
from typing import cast
from src import (InputHolder, ChunkScorePair,
                 get_from_json_file,
                 AnsweredQuestion, MinimalSource,
                 MinimalAnswer, FileAnswer)
from tqdm import tqdm


class SourceEvaluations():
    matches: set[MinimalSource]
    missing: set[MinimalSource]
    extra: set[MinimalSource]

    def __init__(self, matches: set[MinimalSource] | None = None,
                 missing: set[MinimalSource] | None = None,
                 extra: set[MinimalSource] | None = None) -> None:
        self.matches = matches if matches is not None else set()
        self.missing = missing if missing is not None else set()
        self.extra = extra if extra is not None else set()


class Evaluator():
    """
    Evaluator class for evaluating the accuracy of a
    retrieval-augmented generation (RAG) system.
    """

    database: list[ChunkScorePair]

    all_answered_questions: list[AnsweredQuestion]

    all_student_search_results: list[AnsweredQuestion]

    # def __init__(self, arg_inputs: InputHolder) -> None:

    def __init__(self, code_questions_file: Path, docs_questions_file: Path,
                 code_answers_file: Path, docs_answers_file: Path,
                 output_dir_path: Path, ingest_database_path: Path,
                 arg_inputs: InputHolder) -> None:

        self.output_dir_path = output_dir_path

        # self.database = load_ingest_files(ingest_database_path)

        # database_len = len(self.database)
        # if not database_len:
        #     print("No database found. Please run the 'index' mode first.")
        #     return

        self.get_student_search_results()
        if not self.all_student_search_results:
            print("No student search results found. Please provide a valid "
                  "student search results file.")
            return

        answerer = FileAnswer(ingest_database_path, code_questions_file,
                              arg_inputs, to_print=False)

        model_answers = answerer.answers_obj.search_results

        from src.llm_sdk import Small_LLM_Model

        sources: list[SourceEvaluations] = []
        llm = cast(Small_LLM_Model, answerer.answerer._llm)  # pyright: ignore
        answers: list[str] = []
        for student_result, answer in tqdm(zip(
                self.all_student_search_results, model_answers)):
            student_sources = set(student_result.sources)
            retrieved_sources = set(answer.retrieved_sources)
            sources.append(SourceEvaluations(
                student_sources.intersection(retrieved_sources),
                student_sources.difference(retrieved_sources),
                retrieved_sources.difference(student_sources)))

            question_token = llm.encode(
                "I need tou to tell me if the following two phrases are the "
                "same. Answer 'Yes', 'No' or 'Incomplete'. "
                "They are both answers to the same question:"
                f"\n1) '{student_result.question}'"
                f"\n2) '{answer.question}'")

            question_logits = llm.get_logits_from_input_ids(question_token)

            yes = max(question_logits[9693], question_logits[9454],
                      question_logits[9834], question_logits[7414])

            no = max(question_logits[2152], question_logits[2753],
                     question_logits[902], question_logits[2308])

            incomplete = max(question_logits[258], question_logits[96698],
                             question_logits[32143], question_logits[758])

            # yes [9693] [9454] [9834] [7414]
            # no [2152] [2753] [902] [2308]
            # incomplete [258, 14737], [96698], [32143], [758, 14737]

            if yes is max(yes, no, incomplete):
                answers.append("Yes")
            if no is max(yes, no, incomplete):
                answers.append("No")
            if incomplete is max(yes, no, incomplete):
                answers.append("Incomplete")

        self.print(model_answers, sources, answers)

    def get_student_search_results(
            self, student_search_results_path: Path = Path(
                "data/datasets/AnsweredQuestions/dataset_docs_public.json"),
            # questions_file: Path = Path(
            #     "data/datasets/UnansweredQuestions/dataset_docs_public.json")
            ) -> None:
        # self.all_questions = []

        # all_questions_json: list[dict[str, str]] = (
        #     get_from_json_file(questions_file)["rag_questions"]
        # )

        # for q in all_questions_json:
        #     self.all_questions.append(UnansweredQuestion(
        #         question=q["question"],
        #         question_id=q["question_id"]
        #     ))

        self.all_student_search_results = []

        student_search_results_path_json: list[dict[str, str]] = (
            get_from_json_file(student_search_results_path)["rag_questions"]
        )

        for q in student_search_results_path_json:
            sources = cast(list[dict[str, str | int]], q["sources"])
            paths: list[str] = []
            start_chars: list[int] = []
            end_chars: list[int] = []

            for p, sc, ec in [(s["file_path"],
                               s["first_character_index"],
                               s["last_character_index"]) for s in sources]:
                paths.append(cast(str, p))
                start_chars.append(cast(int, sc))
                end_chars.append(cast(int, ec))

            # paths, start_chars, end_chars = zip(*[(s["file_path"],
            #                                        s["first_character_index"],
            #                                        s["last_character_index"])
            #                                        for s in sources])

            self.all_student_search_results.append(AnsweredQuestion(
                question_id=q["question_id"], question=q["question"],
                sources=[MinimalSource(
                    path=p, start_char=sc, end_char=ec)
                    for p, sc, ec in zip(paths, start_chars, end_chars)],
                answer="answer"
            ))

    def print(self, model_answers: list[MinimalAnswer],
              sources: list[SourceEvaluations],
              answers: list[str]) -> None:

        to_print = "Evaluation Results:\n"

        for i, m in enumerate(model_answers):
            to_print += (f"Question {i}: {m.question} - Match: {answers[i]}, "
                         "Sources: "
                         + ("Perfect Match" if (all(
                             s in sources[i].matches
                             for s in m.retrieved_sources) and
                             len(m.retrieved_sources) ==
                             len(sources[i].matches)) else "")
                         + (f"{len(sources[i].extra)} Extra Sources"
                            if any(s in sources[i].extra
                                   for s in m.retrieved_sources) else "")
                         + (f"{len(sources[i].missing)} Missing Sources"
                            if any(s in sources[i].missing
                                   for s in m.retrieved_sources) else "")
                         + "\n\n")

        print(to_print)

        with open(self.output_dir_path / "evaluation_results.txt", "w") as f:
            f.write(to_print)

        # to_print = "Matches:\n"
        # for m in sources.matches:
        #     to_print += f"\t{m.path} [{m.start_char}, {m.end_char}]"
        # to_print += "Extra:"
        # for e in sources.extra:
        #     to_print += f"\t{e.path} [{e.start_char}, {e.end_char}]"
        # to_print += "Missing:"
        # for m in sources.missing:
        #     to_print += f"\t{m.path} [{m.start_char}, {m.end_char}]"

        # to_print += "Answers:"
        # for a in answers:
        #     to_print += f"  {a}"
