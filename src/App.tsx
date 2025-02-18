import  { useState, ChangeEvent, useEffect } from 'react'
import './App.css'

export type Question = {
    id: number
    type: "single" | "multiple" | "marked" | "input"
    question: string
    options?: string[]
    answer: string
    selected?: string | string[]
}

function Quiz() {
    const [questionsPool, setQuestionsPool] = useState<Question[]>([])
    const [currentIndex, setCurrentIndex] = useState(0)
    const [currentQuestion, setCurrentQuestion] = useState<Question>({} as Question)
    const [result, setResult] = useState<string>("")
    const [isLoading, setIsLoading] = useState<boolean>(false)
    const [error, setError] = useState<string>("")

    const maxRetries = 3

    const fetchQuestions = async (retries = maxRetries) => {
        setIsLoading(true)
        setError("")
        try {
            // get the list of files
            const files: any[] = await fetch('https://api.unsuspicious.org/quiz/files')
                .then(response => response.json())
            
            // choose a random file
            const randomFile = files[Math.floor(Math.random() * files.length)]

            const response = await fetch('https://api.unsuspicious.org/quiz/questions/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({ file: randomFile }),
            })
            const data = await response.json()

            // Ensure data is treated as an array:
            const questions = Array.isArray(data) ? data : [data]

            if (questions.length > 0) {
                setQuestionsPool(questions)
                setCurrentIndex(0)
                setCurrentQuestion(questions[0])
            } else {
                setError("No questions available")
            }
        } catch (err) {
            console.error('Error fetching questions:', err)
            if (retries > 0) {
                console.warn(`Retrying API call. Attempts left: ${retries}`)
                await fetchQuestions(retries - 1)
                return
            } else {
                setError("Error fetching questions. Please try again.")
            }
        } finally {
            setIsLoading(false)
        }
    }

    useEffect(() => {
        fetchQuestions()
    }, [])

    const handleNextQuestion = () => {
        if (currentIndex + 1 < questionsPool.length) {
            const newIndex = currentIndex + 1
            setCurrentIndex(newIndex)
            setCurrentQuestion(questionsPool[newIndex])
        } else {
            fetchQuestions()
        }
        setResult("")
    }

    const handleSingleChoice = (option: string) => {
        setCurrentQuestion((prev) => ({ ...prev, selected: option }))
    }

    const handleMultipleChoice = (option: string) => {
        setCurrentQuestion((prev) => {
            const selectedOptions = Array.isArray(prev.selected) ? prev.selected : []
            if (selectedOptions.includes(option)) {
                return { ...prev, selected: selectedOptions.filter((opt) => opt !== option) }
            } else {
                return { ...prev, selected: [...selectedOptions, option] }
            }
        })
    }

    const handleInputChange = (e: ChangeEvent<HTMLInputElement>) => {
        const value = e.target.value
        setCurrentQuestion((prev) => ({ ...prev, selected: value }))
    }

    const handleCheckAnswer = () => {
        const correctAnswer = currentQuestion.answer;
        let isCorrect = false;
    
        if (currentQuestion.type === "single") {
            isCorrect = currentQuestion.selected === correctAnswer;
        } else if (currentQuestion.type === "multiple" || currentQuestion.type === "marked") {
            const selectedArr = Array.isArray(currentQuestion.selected)
                ? currentQuestion.selected
                : [];
            const correctArr = correctAnswer.split(",").map((s) => s.trim()).sort();
            isCorrect =
                selectedArr.length === correctArr.length &&
                selectedArr.sort().join() === correctArr.join();
        } else if (currentQuestion.type === "input") {
            const normalize = (str: string) => {
                // Advanced normalization for better matching
                return str
                    .toLowerCase()
                    .normalize("NFD").replace(/[\u0300-\u036f]/g, "") // Remove diacritics
                    .replace(/[^\w\s]/g, ' ') // Replace punctuation with spaces
                    .replace(/\s+/g, ' ')      // Collapse multiple spaces
                    .trim()
                    .split(' ')                // Split into words
                    .filter(word => word);      // Remove empty strings
            };
    
            const userResponse = (currentQuestion.selected as string) || '';
            const correctNormalized = normalize(correctAnswer);
            const userNormalized = normalize(userResponse);
    
            // Check if all required words are present, allowing extra words
            const allRequiredWordsPresent = correctNormalized.every(word => 
                userNormalized.includes(word)
            );
    
            // Optional: Check for exact match if answer contains special markers
            const exactMatch = userNormalized.join(' ') === correctNormalized.join(' ');
    
            // Use either matching strategy based on presence of special marker
            isCorrect = correctAnswer.includes('*') 
                ? exactMatch
                : allRequiredWordsPresent;
        }
    
        setResult(isCorrect ? "Right" : `Wrong - Correct answer: ${correctAnswer}`);
    };

    const renderOptions = (q: Question) => {
        if (q.type === "single") {
            return q.options?.map((option, index) => (
                <label key={index} className="option">
                    <input
                        type="radio"
                        name={`question-${q.id}`}
                        value={option}
                        checked={q.selected === option}
                        onChange={() => handleSingleChoice(option)}
                    />
                    {option}
                </label>
            ))
        } else if (q.type === "multiple" || q.type === "marked") {
            return q.options?.map((option, index) => {
                const selectedArray = Array.isArray(q.selected) ? q.selected : []
                return (
                    <label key={index} className="option">
                        <input
                            type="checkbox"
                            name={`question-${q.id}`}
                            value={option}
                            checked={selectedArray.includes(option)}
                            onChange={() => handleMultipleChoice(option)}
                        />
                        {option}
                    </label>
                )
            })
        } else if (q.type === "input") {
            return (
                <div className="input-container">
                    <input
                        type="text"
                        placeholder="Type your answer here..."
                        value={(q.selected as string) || ""}
                        onChange={handleInputChange}
                        className="text-input"
                    />
                </div>
            )
        }
        return null
    }

    return (
        <div className="quiz-container">
            {isLoading && <div className="loading">Loading questions...</div>}
            {error && (
                <div className="error">
                    {error}
                    <button onClick={() => fetchQuestions()} className="retry-button">
                        Try Again
                    </button>
                </div>
            )}
            {!isLoading && !error && (
                <div className="question-box">
                    <h2 className="question-text">{currentQuestion.question}</h2>
                    <div className="options-container">{renderOptions(currentQuestion)}</div>
                    <div className="navigation">
                        {!result && (
                            <button onClick={handleCheckAnswer} className="nav-button">
                                Check Answer
                            </button>
                        )}
                        {result && (
                            <>
                                <div className={`result ${result.startsWith("Right") ? "result-right" : "result-wrong"}`}>
                                    <strong>{result}</strong>
                                </div>
                                <button onClick={handleNextQuestion} className="nav-button">
                                    Next Question
                                </button>
                            </>
                        )}
                    </div>
                </div>
            )}
        </div>
    )
}

function App() {
    return (
        <div className="App">
            <h1 className="app-title">CPES Quiz</h1>
            <Quiz />
        </div>
    )
}

export default App