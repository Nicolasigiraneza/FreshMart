
pipeline {
    agent any

    stages {
        stage('Build Backend') {
            steps {
                echo 'Building FreshMart Flask backend...'
                sh 'docker build -t freshmart-backend:activity3 /workspace/freshmart/backend'
            }
        }

        stage('Build Frontend') {
            steps {
                echo 'Building FreshMart Nginx frontend...'
                sh 'docker build -t freshmart-frontend:activity3 /workspace/freshmart/frontend'
            }
        }

        stage('Run Tests') {
            steps {
                echo 'Building FreshMart automated test runner...'

                sh '''
                    docker build \
                        -f /workspace/freshmart/tests/Dockerfile \
                        -t freshmart-test-runner:activity4 \
                        /workspace/freshmart
                '''

                echo 'Running unit and integration tests...'

                withCredentials([string(
                    credentialsId: 'freshmart-test-database-url',
                    variable: 'TEST_DATABASE_URL'
                )]) {
                    sh '''
                        docker run --rm \
                            --network freshmart-test-network \
                            -e TEST_DATABASE_URL="$TEST_DATABASE_URL" \
                            freshmart-test-runner:activity4
                    '''
                }
            }
        }

        stage('Static Application Security Testing') {
            steps {
                echo 'Building FreshMart Bandit security scanner...'

                sh '''
                    docker build \
                        -f /workspace/freshmart/security/Dockerfile \
                        -t freshmart-sast:activity5 \
                        /workspace/freshmart
                '''

                echo 'Scanning FreshMart backend with Bandit...'

                sh '''
                    docker rm -f freshmart-sast-report >/dev/null 2>&1 || true

                    docker run \
                        --name freshmart-sast-report \
                        freshmart-sast:activity5

                    docker cp \
                        freshmart-sast-report:/scan/bandit-report.json \
                        /workspace/freshmart/security/bandit-report.json

                    docker rm freshmart-sast-report

                    mkdir -p "$WORKSPACE/security"

                    cp \
                        /workspace/freshmart/security/bandit-report.json \
                        "$WORKSPACE/security/bandit-report.json"
                '''

                echo 'Archiving Bandit security report...'

                archiveArtifacts artifacts: 'security/bandit-report.json',
                                 fingerprint: true
            }
        }
    }

    post {
        success {
            echo 'FreshMart Activities 3, 4 and 5: Builds, automated tests and security scanning completed successfully!'
        }

        failure {
            echo 'FreshMart CI pipeline failed. Check the console output.'
        }
    }
}
