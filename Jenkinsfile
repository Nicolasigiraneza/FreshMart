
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

                stage('Deploy FreshMart') {
            steps {
                echo 'Deploying FreshMart using the existing Docker Compose project...'

                sh '''
                    docker compose \
                        --project-name freshmartsms \
                        --env-file /workspace/freshmart/.env \
                        -f /workspace/freshmart/docker-compose.yml \
                        --project-directory /workspace/freshmart \
                        up -d --build
                '''

                echo 'Waiting for FreshMart backend health...'

                sh '''
                    attempt=1

                    while [ "$attempt" -le 30 ]; do
                        status=$(docker inspect \
                            --format='{{.State.Health.Status}}' \
                            freshmart-sms-backend 2>/dev/null || true)

                        if [ "$status" = "healthy" ]; then
                            echo "Backend is healthy."
                            break
                        fi

                        echo "Waiting for backend... attempt $attempt/30"
                        sleep 2
                        attempt=$((attempt + 1))
                    done

                    status=$(docker inspect \
                        --format='{{.State.Health.Status}}' \
                        freshmart-sms-backend)

                    if [ "$status" != "healthy" ]; then
                        echo "Backend health check failed."
                        exit 1
                    fi
                '''

                echo 'Checking FreshMart frontend...'

                sh '''
                    docker exec freshmart-sms-frontend \
                        wget -q -O /dev/null http://127.0.0.1/

                    echo "Frontend is responding successfully."
                '''

                echo 'Checking FreshMart database...'

                sh '''
                    status=$(docker inspect \
                        --format='{{.State.Health.Status}}' \
                        freshmart-db)

                    if [ "$status" != "healthy" ]; then
                        echo "Database health check failed."
                        exit 1
                    fi

                    echo "Database is healthy."
                '''

                echo 'FreshMart deployment verification completed.'
            }
        }    
    }

    post {
        success {
            echo 'FreshMart CI/CD pipeline completed successfully!'
            echo 'Application: http://localhost:8086'
        }

        failure {
            echo 'FreshMart pipeline failed. Check the console output.'
        }
    }
}
