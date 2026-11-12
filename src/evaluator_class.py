from __future__ import annotations
from pathlib import Path
# import json
from typing import Any, cast
from src import (InputHolder, ChunkScorePair, Chunk,
                 get_from_json_file,
                 UnansweredQuestion, AnsweredQuestion, MinimalSource,
                 MinimalAnswer, StudentSearchResults,
                 StudentSearchResultsAndAnswer, FileAnswer,
                 MinimalSearchResults)
from tqdm import tqdm
import json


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

        # self.database = self._load_ingest_files(ingest_database_path)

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

        answers = answerer.answers_obj.search_results

        sources = True
        for student_result, answer in zip(
                self.all_student_search_results, answers):
            if set(answer.retrieved_sources).issubset(
                    student_result.sources):
                sorces = True

    # def _load_ingest_files(self, ingest_database_path: Path
    #                        ) -> list[ChunkScorePair]:

    #     database_ingest_out: list[ChunkScorePair] = []

    #     files: list[Path] | tqdm[Path] = list(ingest_database_path.rglob("*"))

    #     print("\nLoading Ingested Database from:", ingest_database_path)
    #     if len(files) > 500:
    #         files = tqdm(files)

    #     for path in files:
    #         # print()
    #         # print(path)
    #         if path.is_dir():
    #             # print("skip", flush=True)
    #             continue
    #         elif path.is_file():
    #             new_file: list[dict[str, Any]] = (
    #                 get_from_json_file(path))
    #             add_chunks: list[ChunkScorePair] = []
    #             for chunk in new_file:
    #                 # print()
    #                 # print(chunk)
    #                 # print()
    #                 id: str = chunk["id"]
    #                 chunk_path: str = chunk["path"]
    #                 type: str = chunk["type"]
    #                 parent: str = chunk["parent"]
    #                 start_char: int = chunk["start_char"]
    #                 end_char: int = chunk["end_char"]
    #                 content: str = chunk["content"]
    #                 vector: list[int] = chunk["vector"]
    #                 add_chunks.append(ChunkScorePair(id=id, chunk=Chunk(
    #                     id=id, path=chunk_path, type=type, parent=parent,
    #                     start_char=start_char, end_char=end_char,
    #                     content=content, content_vector=vector), score=0))
    #                 # print()
    #                 # print(add_chunks[-1])
    #                 # print()
    #         else:
    #             continue

    #         database_ingest_out += add_chunks

    #     print()

    #     return database_ingest_out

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
